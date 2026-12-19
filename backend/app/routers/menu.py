"""家庭小馆 API 路由 — 菜单库、点单生成菜单、购物清单"""
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_account
from ..config import get_settings
from ..database import get_db
from ..models.account import Account
from ..models.dish import Dish
from ..models.dish_order import DishOrder, DishOrderItem
from ..services import menu_service
from ..services.notification_service import notify_new_share, share_snapshot
from ..sharing_utils import (
    build_access_filter,
    build_group_only_filter,
    can_access_group_item,
    can_access_item,
    can_modify_group_item,
    can_modify_item,
    shared_with_from_json,
    shared_with_to_json,
)
from .shopping import ShoppingItemResponse

router = APIRouter(prefix="/api/menu", tags=["menu"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# 按文件头识别真实格式，不依赖客户端上报的 Content-Type：
# 安卓 WebView / 部分相册应用会给出 application/octet-stream、image/jpg 等，
# 只信 MIME 会导致手机端上传被 415 拒绝。
IMAGE_SIGNATURES = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


def _detect_image_ext(contents: bytes) -> Optional[str]:
    """返回文件头对应的扩展名，无法识别时返回 None"""
    for signature, ext in IMAGE_SIGNATURES:
        if contents.startswith(signature):
            return ext
    if contents[:4] == b"RIFF" and contents[8:12] == b"WEBP":
        return ".webp"
    return None


# ==================== 请求/响应模型 ====================

class MenuIngredient(BaseModel):
    name: str
    amount: Optional[str] = None

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        name = (v or "").strip()
        if not name:
            raise ValueError("食材名称不能为空")
        if len(name) > menu_service.MAX_INGREDIENT_NAME:
            raise ValueError(f"食材名称不能超过 {menu_service.MAX_INGREDIENT_NAME} 个字符")
        return name

    @field_validator("amount")
    @classmethod
    def check_amount(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        amount = v.strip()
        if not amount:
            return None
        if len(amount) > menu_service.MAX_INGREDIENT_AMOUNT:
            raise ValueError(f"食材数量不能超过 {menu_service.MAX_INGREDIENT_AMOUNT} 个字符")
        return amount


def _check_scope(v: Optional[str]) -> Optional[str]:
    if v is not None and v not in ("personal", "shared"):
        raise ValueError("可见范围必须为 personal / shared")
    return v


def _check_dish_name(v: Optional[str], allow_none: bool = False) -> Optional[str]:
    if v is None:
        if allow_none:
            return None
        raise ValueError("菜名不能为空")
    name = v.strip()
    if not name:
        raise ValueError("菜名不能为空")
    if len(name) > 100:
        raise ValueError("菜名不能超过 100 个字符")
    return name


class DishCreate(BaseModel):
    name: str
    category: str = "other"
    description: Optional[str] = None
    image_url: Optional[str] = None
    ingredients: list[MenuIngredient] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    available: bool = True

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return _check_dish_name(v)

    @field_validator("category")
    @classmethod
    def check_category(cls, v: str) -> str:
        menu_service.validate_category(v)
        return v

    @field_validator("description")
    @classmethod
    def check_description(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > 1000:
            raise ValueError("菜品介绍不能超过 1000 个字符")
        return text

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, v: Optional[str]) -> Optional[str]:
        return menu_service.validate_image_url(v)

    @field_validator("ingredients")
    @classmethod
    def check_ingredients(cls, v: list[MenuIngredient]) -> list[MenuIngredient]:
        menu_service.validate_ingredients([item.model_dump() for item in v])
        return v

    @field_validator("tags")
    @classmethod
    def check_tags(cls, v: list[str]) -> list[str]:
        return menu_service.validate_tags(v)


class DishUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None
    ingredients: Optional[list[MenuIngredient]] = None
    tags: Optional[list[str]] = None
    available: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def check_name(cls, v: Optional[str]) -> Optional[str]:
        return _check_dish_name(v, allow_none=True)

    @field_validator("category")
    @classmethod
    def check_category(cls, v: Optional[str]) -> Optional[str]:
        menu_service.validate_category(v)
        return v

    @field_validator("description")
    @classmethod
    def check_description(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > 1000:
            raise ValueError("菜品介绍不能超过 1000 个字符")
        return text

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, v: Optional[str]) -> Optional[str]:
        return menu_service.validate_image_url(v)

    @field_validator("ingredients")
    @classmethod
    def check_ingredients(cls, v: Optional[list[MenuIngredient]]) -> Optional[list[MenuIngredient]]:
        if v is not None:
            menu_service.validate_ingredients([item.model_dump() for item in v])
        return v

    @field_validator("tags")
    @classmethod
    def check_tags(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        return menu_service.validate_tags(v)


class DishResponse(BaseModel):
    id: int
    name: str
    category: str
    description: Optional[str]
    image_url: Optional[str]
    ingredients: list[MenuIngredient] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    available: bool
    created_by: str
    group_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, dish: Dish) -> "DishResponse":
        return cls(
            id=dish.id,
            name=dish.name,
            category=dish.category,
            description=dish.description,
            image_url=dish.image_url,
            ingredients=[
                MenuIngredient(**item)
                for item in menu_service.ingredients_from_json(dish.ingredients)
            ],
            tags=menu_service.tags_from_json(dish.tags),
            available=dish.available,
            created_by=dish.created_by,
            group_id=dish.group_id,
            created_at=dish.created_at,
            updated_at=dish.updated_at,
        )


class MenuRecommendItem(BaseModel):
    """单道推荐菜"""
    dish: DishResponse
    slot: str
    slot_label: str
    reason: str
    recent: bool = False
    excluded: bool = False
    overlap: bool = False


class MenuRecommendResponse(BaseModel):
    """「今天吃什么」推荐结果"""
    items: list[MenuRecommendItem] = Field(default_factory=list)
    count: int
    attempt: int
    limited: bool = False
    fallback: bool = False
    message: Optional[str] = None


class MenuOrderItemInput(BaseModel):
    dish_id: Optional[int] = None
    dish_name: Optional[str] = None
    quantity: int = 1
    notes: Optional[str] = None

    @field_validator("quantity")
    @classmethod
    def check_quantity(cls, v: int) -> int:
        if v < 1 or v > menu_service.MAX_ITEM_QUANTITY:
            raise ValueError(
                f"数量必须在 1 ~ {menu_service.MAX_ITEM_QUANTITY} 之间"
            )
        return v

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > 500:
            raise ValueError("备注不能超过 500 个字符")
        return text


class MenuOrderCreate(BaseModel):
    title: Optional[str] = None
    notes: Optional[str] = None
    items: list[MenuOrderItemInput] = Field(default_factory=list)
    scope: str = "shared"
    shared_with: Optional[list[str]] = None

    @field_validator("title")
    @classmethod
    def check_title(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        title = v.strip()
        if not title:
            return None
        if len(title) > 100:
            raise ValueError("菜单标题不能超过 100 个字符")
        return title

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > 500:
            raise ValueError("备注不能超过 500 个字符")
        return text

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: str) -> str:
        return _check_scope(v)


class MenuOrderUpdate(BaseModel):
    title: Optional[str] = None
    notes: Optional[str] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None

    @field_validator("title")
    @classmethod
    def check_title(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        title = v.strip()
        if not title:
            raise ValueError("菜单标题不能为空")
        if len(title) > 100:
            raise ValueError("菜单标题不能超过 100 个字符")
        return title

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > 500:
            raise ValueError("备注不能超过 500 个字符")
        return text

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: Optional[str]) -> Optional[str]:
        return _check_scope(v)


class MenuOrderItemUpdate(BaseModel):
    quantity: Optional[int] = None
    notes: Optional[str] = None

    @field_validator("quantity")
    @classmethod
    def check_quantity(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return None
        if v < 1 or v > menu_service.MAX_ITEM_QUANTITY:
            raise ValueError(
                f"数量必须在 1 ~ {menu_service.MAX_ITEM_QUANTITY} 之间"
            )
        return v

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > 500:
            raise ValueError("备注不能超过 500 个字符")
        return text


class MenuOrderItemResponse(BaseModel):
    id: int
    dish_id: Optional[int]
    dish_name: str
    image_url: Optional[str]
    category: str
    ingredients: list[MenuIngredient] = Field(default_factory=list)
    quantity: int
    notes: Optional[str]
    created_by: str
    created_at: datetime

    @classmethod
    def from_orm_model(cls, item: DishOrderItem) -> "MenuOrderItemResponse":
        return cls(
            id=item.id,
            dish_id=item.dish_id,
            dish_name=item.dish_name,
            image_url=item.image_url,
            category=item.category,
            ingredients=[
                MenuIngredient(**ingredient)
                for ingredient in menu_service.ingredients_from_json(item.ingredients)
            ],
            quantity=item.quantity,
            notes=item.notes,
            created_by=item.created_by,
            created_at=item.created_at,
        )


class MenuOrderResponse(BaseModel):
    id: int
    title: str
    notes: Optional[str]
    items: list[MenuOrderItemResponse] = Field(default_factory=list)
    dish_count: int
    item_count: int
    scope: str
    shared_with: list[str] = Field(default_factory=list)
    created_by: str
    group_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    @classmethod
    def from_orm_model(
        cls, order: DishOrder, items: list[DishOrderItem]
    ) -> "MenuOrderResponse":
        return cls(
            id=order.id,
            title=order.title,
            notes=order.notes,
            items=[MenuOrderItemResponse.from_orm_model(item) for item in items],
            dish_count=len(items),
            item_count=sum(item.quantity for item in items),
            scope=order.scope,
            shared_with=shared_with_from_json(order.shared_with),
            created_by=order.created_by,
            group_id=order.group_id,
            created_at=order.created_at,
            updated_at=order.updated_at,
        )


class MenuShoppingResponse(BaseModel):
    created: int
    skipped_existing: int
    items_without_ingredients: int
    items: list[ShoppingItemResponse] = Field(default_factory=list)


class UploadResponse(BaseModel):
    url: str
    filename: str


# ==================== 辅助函数 ====================

async def _get_dish_or_404(db: AsyncSession, dish_id: int) -> Dish:
    dish = await db.get(Dish, dish_id)
    if not dish:
        raise HTTPException(status_code=404, detail="菜品不存在")
    return dish


async def _get_order_or_404(db: AsyncSession, order_id: int) -> DishOrder:
    order = await db.get(DishOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="菜单不存在")
    return order


def _order_response(order: DishOrder, items: list[DishOrderItem]) -> MenuOrderResponse:
    return MenuOrderResponse.from_orm_model(order, items)


# ==================== 图片上传 ====================

@router.post("/upload", response_model=UploadResponse)
async def upload_image(
    file: UploadFile = File(...),
    account: Account = Depends(get_current_account),
):
    """上传菜品图片，返回可直接访问的相对地址"""
    contents = await file.read(MAX_UPLOAD_BYTES + 1)
    if not contents:
        raise HTTPException(status_code=422, detail="图片内容不能为空")
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"图片不能超过 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB",
        )

    ext = _detect_image_ext(contents)
    if ext is None:
        raise HTTPException(
            status_code=415,
            detail="只支持 JPG / PNG / WebP / GIF 图片（无法识别文件内容）",
        )

    settings = get_settings()
    target_dir = Path(settings.FILES_DIR) / "menu"
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    (target_dir / filename).write_bytes(contents)

    return UploadResponse(url=f"/files/menu/{filename}", filename=filename)


# ==================== 菜单库 ====================

@router.get("/dishes", response_model=list[DishResponse])
async def list_dishes(
    category: Optional[str] = Query(None, description="分类筛选"),
    keyword: Optional[str] = Query(None, max_length=100, description="菜名/介绍/标签搜索"),
    available: Optional[bool] = Query(None, description="仅看可点/已下架"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取家庭菜单库（同组共享，与上传者无关）"""
    try:
        menu_service.validate_category(category)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    query = select(Dish).where(
        build_group_only_filter(Dish, account.group_id)
    )
    if category:
        query = query.where(Dish.category == category)
    if available is not None:
        query = query.where(Dish.available == available)
    if keyword:
        pattern = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                Dish.name.like(pattern),
                Dish.description.like(pattern),
                Dish.tags.like(pattern),
            )
        )

    result = await db.execute(query)
    dishes = menu_service.sort_dishes(list(result.scalars().all()))
    return [DishResponse.from_orm_model(dish) for dish in dishes]


@router.get("/recommend", response_model=MenuRecommendResponse)
async def recommend_menu(
    count: int = Query(3, ge=1, le=menu_service.RECOMMEND_MAX_COUNT, description="推荐几道菜"),
    attempt: int = Query(0, ge=0, le=100000, description="换一批时递增的批次号"),
    exclude_ids: Optional[str] = Query(None, description="尽量避开的菜品ID，逗号分隔"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """「今天吃什么」：按荤素汤搭配推荐菜品，自动避开最近点过的菜"""
    excluded: set[int] = set()
    if exclude_ids:
        for piece in exclude_ids.split(","):
            piece = piece.strip()
            if not piece:
                continue
            try:
                excluded.add(int(piece))
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail="exclude_ids 必须是逗号分隔的菜品ID"
                ) from exc

    result = await menu_service.recommend_dishes(
        db,
        str(account.id),
        account.group_id,
        count=count,
        attempt=attempt,
        exclude_ids=excluded,
    )
    items = [
        MenuRecommendItem(
            dish=DishResponse.from_orm_model(entry["dish"]),
            slot=entry["slot"],
            slot_label=entry["slot_label"],
            reason=entry["reason"],
            recent=bool(entry["flags"].get("recent")),
            excluded=bool(entry["flags"].get("excluded")),
            overlap=bool(entry["flags"].get("overlap")),
        )
        for entry in result["items"]
    ]
    return MenuRecommendResponse(
        items=items,
        count=result["count"],
        attempt=result["attempt"],
        limited=result["limited"],
        fallback=result["fallback"],
        message=result["message"],
    )


@router.post("/dishes", response_model=DishResponse)
async def create_dish(
    data: DishCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """上传一道菜到家庭菜单库（任何家庭成员都可以上传）"""
    if account.group_id is None:
        raise HTTPException(
            status_code=400, detail="请先加入家庭组，菜品会共享给全家人"
        )

    dish = Dish(
        name=data.name,
        category=data.category,
        description=data.description,
        image_url=data.image_url,
        ingredients=menu_service.ingredients_to_json(
            [item.model_dump() for item in data.ingredients]
        ),
        tags=menu_service.tags_to_json(data.tags),
        available=data.available,
        created_by=str(account.id),
        group_id=account.group_id,
    )
    db.add(dish)
    await db.commit()
    await db.refresh(dish)
    return DishResponse.from_orm_model(dish)


@router.get("/dishes/{dish_id}", response_model=DishResponse)
async def get_dish(
    dish_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """查看菜品详情"""
    dish = await _get_dish_or_404(db, dish_id)
    if not can_access_group_item(dish, account.group_id):
        raise HTTPException(status_code=403, detail="无权查看此菜品")
    return DishResponse.from_orm_model(dish)


@router.put("/dishes/{dish_id}", response_model=DishResponse)
async def update_dish(
    dish_id: int,
    data: DishUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """修改菜品（同组任何成员都可以修改）"""
    dish = await _get_dish_or_404(db, dish_id)
    if not can_modify_group_item(dish, account.group_id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此菜品")

    fields = data.model_fields_set

    if "name" in fields:
        if not data.name:
            raise HTTPException(status_code=422, detail="菜名不能为空")
        dish.name = data.name
    if "category" in fields:
        if data.category is None:
            raise HTTPException(status_code=422, detail="分类不能为空")
        dish.category = data.category
    if "description" in fields:
        dish.description = data.description
    if "image_url" in fields:
        dish.image_url = data.image_url
    if "ingredients" in fields:
        dish.ingredients = (
            menu_service.ingredients_to_json(
                [item.model_dump() for item in data.ingredients]
            )
            if data.ingredients is not None
            else None
        )
    if "tags" in fields:
        dish.tags = menu_service.tags_to_json(data.tags)
    if "available" in fields:
        if data.available is None:
            raise HTTPException(status_code=422, detail="上架状态不能为空")
        dish.available = data.available

    dish.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(dish)
    return DishResponse.from_orm_model(dish)


@router.delete("/dishes/{dish_id}")
async def delete_dish(
    dish_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """从家庭菜单库删除菜品（同组任何成员都可以删除）"""
    dish = await _get_dish_or_404(db, dish_id)
    if not can_modify_group_item(dish, account.group_id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此菜品")

    name = dish.name
    # 历史菜单保留快照，仅解除对已删除菜品的引用（SQLite 默认不启用外键级联）
    await db.execute(
        update(DishOrderItem)
        .where(DishOrderItem.dish_id == dish_id)
        .values(dish_id=None)
    )
    await db.delete(dish)
    await db.commit()
    return {"status": "ok", "message": f"已从菜单库删除「{name}」"}


# ==================== 点单 / 菜单 ====================

@router.get("/orders", response_model=list[MenuOrderResponse])
async def list_orders(
    limit: int = Query(30, ge=1, le=200, description="返回数量"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取同组可见的菜单记录"""
    query = (
        select(DishOrder)
        .where(build_access_filter(DishOrder, str(account.id), account.group_id))
        .order_by(DishOrder.created_at.desc(), DishOrder.id.desc())
        .limit(limit)
    )

    result = await db.execute(query)
    orders = list(result.scalars().all())
    items_by_order = await menu_service.fetch_items_by_order_ids(
        db, [order.id for order in orders]
    )
    return [
        _order_response(order, items_by_order.get(order.id, []))
        for order in orders
    ]


@router.post("/orders", response_model=MenuOrderResponse)
async def create_order(
    data: MenuOrderCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """点菜并生成菜单"""
    if not data.items:
        raise HTTPException(status_code=422, detail="请至少点一道菜")

    shared_with_json = (
        shared_with_to_json(data.shared_with)
        if data.scope == "shared" and data.shared_with
        else None
    )
    try:
        order, items = await menu_service.create_order(
            db,
            str(account.id),
            account.group_id,
            data.title,
            data.notes,
            data.items,
            scope=data.scope,
            shared_with_json=shared_with_json,
        )
    except menu_service.MenuServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _order_response(order, items)


@router.get("/orders/{order_id}", response_model=MenuOrderResponse)
async def get_order(
    order_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """查看生成的菜单"""
    order = await _get_order_or_404(db, order_id)
    if not can_access_item(order, account.id, account.group_id):
        raise HTTPException(status_code=403, detail="无权查看此菜单")
    items = await menu_service.fetch_order_items(db, order_id)
    return _order_response(order, items)


@router.put("/orders/{order_id}", response_model=MenuOrderResponse)
async def update_order(
    order_id: int,
    data: MenuOrderUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """修改菜单标题、备注或共享范围（仅创建者或管理员）"""
    order = await _get_order_or_404(db, order_id)
    if not can_modify_item(order, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此菜单")

    before_share = share_snapshot(order)
    fields = data.model_fields_set

    if "title" in fields:
        if not data.title:
            raise HTTPException(status_code=422, detail="菜单标题不能为空")
        order.title = data.title
    if "notes" in fields:
        order.notes = data.notes

    if "scope" in fields or "shared_with" in fields:
        if "scope" in fields:
            if data.scope is None:
                raise HTTPException(status_code=422, detail="可见范围不能为空")
            effective_scope = data.scope
        elif "shared_with" in fields and data.shared_with:
            effective_scope = "shared"
        else:
            effective_scope = order.scope

        if "shared_with" in fields:
            effective_shared = data.shared_with or []
        else:
            effective_shared = shared_with_from_json(order.shared_with)

        if effective_scope == "personal":
            order.scope = "personal"
            order.shared_with = None
            order.group_id = None
        elif effective_shared:
            order.scope = "shared"
            order.shared_with = shared_with_to_json(effective_shared)
            order.group_id = None
        else:
            order.scope = "shared"
            order.shared_with = None
            order.group_id = await menu_service.creator_group_id(
                db, order.created_by, str(account.id), account.group_id
            )

    order.updated_at = datetime.now(timezone.utc)
    await notify_new_share(
        db, order, actor_id=account.id, domain="menu_order", before=before_share
    )
    await db.commit()
    await db.refresh(order)
    items = await menu_service.fetch_order_items(db, order_id)
    return _order_response(order, items)


@router.delete("/orders/{order_id}")
async def delete_order(
    order_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除生成的菜单"""
    order = await _get_order_or_404(db, order_id)
    if not can_modify_item(order, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此菜单")

    title = order.title
    await db.execute(delete(DishOrderItem).where(DishOrderItem.order_id == order_id))
    await db.delete(order)
    await db.commit()
    return {"status": "ok", "message": f"已删除菜单「{title}」"}


@router.post("/orders/{order_id}/items", response_model=MenuOrderResponse)
async def add_order_items(
    order_id: int,
    data: MenuOrderCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """继续点菜：往未完成的菜单里加菜"""
    order = await _get_order_or_404(db, order_id)
    if not (account.role == "admin" or can_access_item(order, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此菜单")
    if not data.items:
        raise HTTPException(status_code=422, detail="请至少点一道菜")

    items = await menu_service.fetch_order_items(db, order_id)
    try:
        await menu_service.append_order_items(
            db,
            order,
            items,
            data.items,
            str(account.id),
            account.group_id,
        )
    except menu_service.MenuServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    items = await menu_service.fetch_order_items(db, order_id)
    return _order_response(order, items)


@router.put(
    "/orders/{order_id}/items/{item_id}",
    response_model=MenuOrderResponse,
)
async def update_order_item(
    order_id: int,
    item_id: int,
    data: MenuOrderItemUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """修改菜单里某道菜的数量或备注"""
    order = await _get_order_or_404(db, order_id)
    if not (account.role == "admin" or can_access_item(order, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此菜单")

    item = await db.get(DishOrderItem, item_id)
    if not item or item.order_id != order_id:
        raise HTTPException(status_code=404, detail="菜品不在该菜单中")

    is_order_modifier = can_modify_item(order, account.id, account.role == "admin")
    if not is_order_modifier and item.created_by != str(account.id):
        raise HTTPException(status_code=403, detail="无权修改这道菜")

    fields = data.model_fields_set
    if "quantity" in fields:
        if data.quantity is None:
            raise HTTPException(status_code=422, detail="数量不能为空")
        item.quantity = data.quantity
    if "notes" in fields:
        item.notes = data.notes

    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    items = await menu_service.fetch_order_items(db, order_id)
    return _order_response(order, items)


@router.delete(
    "/orders/{order_id}/items/{item_id}",
    response_model=MenuOrderResponse,
)
async def delete_order_item(
    order_id: int,
    item_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """从菜单里去掉一道菜"""
    order = await _get_order_or_404(db, order_id)
    if not (account.role == "admin" or can_access_item(order, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此菜单")

    item = await db.get(DishOrderItem, item_id)
    if not item or item.order_id != order_id:
        raise HTTPException(status_code=404, detail="菜品不在该菜单中")

    is_order_modifier = can_modify_item(order, account.id, account.role == "admin")
    if not is_order_modifier and item.created_by != str(account.id):
        raise HTTPException(status_code=403, detail="无权删除这道菜")

    await db.delete(item)
    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    items = await menu_service.fetch_order_items(db, order_id)
    return _order_response(order, items)


@router.post(
    "/orders/{order_id}/shopping-list",
    response_model=MenuShoppingResponse,
)
async def generate_order_shopping_list(
    order_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """根据菜单里的食材生成购物清单"""
    order = await _get_order_or_404(db, order_id)
    if not (account.role == "admin" or can_access_item(order, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此菜单")

    items = await menu_service.fetch_order_items(db, order_id)
    result = await menu_service.generate_order_shopping_list(
        db, order, items, str(account.id), account.group_id
    )
    return MenuShoppingResponse(
        created=result["created"],
        skipped_existing=result["skipped_existing"],
        items_without_ingredients=result["items_without_ingredients"],
        items=[
            ShoppingItemResponse.from_orm_model(item) for item in result["items"]
        ],
    )

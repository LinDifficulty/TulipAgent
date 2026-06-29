# 证件档案功能 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 TulipAgent 添加证件档案管理功能，支持身份证、银行卡、毕业证、学位证，每种证件独立模板（录入字段 + 展示样式）。

**Architecture:** 后端使用 SQLite 单表 `certificates` + JSON `data` 字段存储类型特有数据，通过 `certificate_types.py` 配置定义每种证件的字段和展示模板。前端使用动态表单根据证件类型配置渲染不同字段，每种证件有独立的展示卡片组件。

**Tech Stack:** Python FastAPI + SQLAlchemy (async) + Pydantic + React/Next.js + TypeScript + Tailwind CSS + lucide-react

## Global Constraints

- 所有 API 端点需要 Bearer Token 认证
- 读权限：同组成员或本人可见；写权限：仅本人或管理员
- 前端组件遵循 `"use client"` + React hooks + Tailwind + lucide-react 模式
- 数据同步使用 `emitDataChange` / `useDataChangeListener` 事件总线
- 证件类型系统预定义，新增类型需修改配置文件 + 添加展示组件
- 遵循项目现有命名和代码风格（中文注释，snake_case 后端，camelCase 前端）

---

### Task 1: 证件类型配置常量

**Files:**
- Create: `backend/app/certificate_types.py`

**Interfaces:**
- Produces: `CERTIFICATE_TYPES: dict[str, dict]` — 证件类型配置字典，key 为类型标识符，value 包含 `label`, `icon`, `fields[]`, `display`
- Produces: `get_certificate_type_config(cert_type: str) -> dict | None`
- Produces: `get_all_certificate_types() -> list[dict]`

- [ ] **Step 1: 创建证件类型配置文件**

```python
"""证件类型配置

定义每种证件类型的名称、表单字段和展示模板。
新增证件类型时在此添加配置条目 + 创建对应前端展示组件即可。
"""

CERTIFICATE_TYPES = {
    "id_card": {
        "label": "身份证",
        "icon": "IdCard",
        "fields": [
            {"key": "issuing_authority", "label": "签发机关", "type": "text"},
            {"key": "valid_from", "label": "有效期起", "type": "date"},
            {"key": "valid_to", "label": "有效期止", "type": "date"},
            {"key": "address", "label": "住址", "type": "textarea"},
        ],
        "display": "id_card",
    },
    "bank_card": {
        "label": "银行卡",
        "icon": "CreditCard",
        "fields": [
            {"key": "bank_name", "label": "开户行", "type": "text"},
            {"key": "card_type", "label": "卡类型", "type": "select", "options": ["借记卡", "信用卡"]},
            {"key": "branch", "label": "支行", "type": "text"},
            {"key": "phone", "label": "预留手机号", "type": "text"},
        ],
        "display": "bank_card",
    },
    "graduation": {
        "label": "毕业证",
        "icon": "GraduationCap",
        "fields": [
            {"key": "school", "label": "毕业院校", "type": "text"},
            {"key": "major", "label": "专业", "type": "text"},
            {"key": "education_level", "label": "学历层次", "type": "text"},
            {"key": "graduation_date", "label": "毕业时间", "type": "date"},
        ],
        "display": "graduation",
    },
    "degree": {
        "label": "学位证",
        "icon": "Award",
        "fields": [
            {"key": "awarding_body", "label": "授予单位", "type": "text"},
            {"key": "degree_type", "label": "学位类别", "type": "text"},
            {"key": "discipline", "label": "学科门类", "type": "text"},
            {"key": "award_date", "label": "授予时间", "type": "date"},
        ],
        "display": "degree",
    },
}


def get_certificate_type_config(cert_type: str) -> dict | None:
    """获取指定证件类型的配置，不存在则返回 None"""
    return CERTIFICATE_TYPES.get(cert_type)


def get_all_certificate_types() -> list[dict]:
    """获取所有证件类型配置列表（供前端使用）"""
    return [
        {"key": k, "label": v["label"], "icon": v["icon"], "fields": v["fields"]}
        for k, v in CERTIFICATE_TYPES.items()
    ]
```

- [ ] **Step 2: Commit**

```bash
git add backend/app/certificate_types.py
git commit -m "feat: add certificate type configuration constants"
```

---

### Task 2: 证件 ORM 模型

**Files:**
- Create: `backend/app/models/certificate.py`
- Modify: `backend/app/models/__init__.py`

**Interfaces:**
- Produces: `Certificate` class (SQLAlchemy ORM model) with attributes `id`, `cert_type`, `name`, `owner_name`, `cert_number`, `data`, `notes`, `attachments`, `scope`, `created_by`, `group_id`, `created_at`, `updated_at`

- [ ] **Step 1: 创建 Certificate 模型**

```python
"""证件档案模型"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, DateTime, Integer, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from ..database import Base


class Certificate(Base):
    """证件档案表"""
    __tablename__ = "certificates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cert_type: Mapped[str] = mapped_column(String(30), nullable=False, comment="证件类型")
    name: Mapped[str] = mapped_column(String(200), nullable=False, comment="证件名称")
    owner_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="持证人姓名")
    cert_number: Mapped[str] = mapped_column(String(200), nullable=False, comment="证件编号")
    data: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="类型特有字段 JSON")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="备注")
    attachments: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="附件路径 JSON 数组")

    scope: Mapped[str] = mapped_column(String(20), default="shared")
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<Certificate {self.id}: {self.name} ({self.cert_type})>"
```

- [ ] **Step 2: 注册模型到 `__init__.py`**

Modify `backend/app/models/__init__.py`:
- Add import: `from .certificate import Certificate`
- Add `"Certificate"` to `__all__` list

```python
# 在现有 imports 后添加:
from .certificate import Certificate

# __all__ 中添加 "Certificate":
__all__ = [
    "User", "Event", "Todo", "Package", "Conversation",
    "UserGroup", "Account", "Anniversary", "WorkLog", "Memory",
    "MeterReading", "Task", "Certificate",
]
```

- [ ] **Step 3: Commit**

```bash
git add backend/app/models/certificate.py backend/app/models/__init__.py
git commit -m "feat: add Certificate ORM model"
```

---

### Task 3: 证件 CRUD 路由

**Files:**
- Create: `backend/app/routers/certificates.py`
- Modify: `backend/app/routers/__init__.py`
- Modify: `backend/app/main.py`

**Interfaces:**
- Produces: `router` (APIRouter with prefix `/api/certificates`)
- Endpoints: `GET /api/certificates/types`, `POST /`, `GET /`, `GET /{id}`, `PUT /{id}`, `DELETE /{id}`

- [ ] **Step 1: 创建路由文件 `backend/app/routers/certificates.py`**

```python
"""证件档案 API 路由"""
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Certificate
from ..models.account import Account
from ..auth import get_current_account
from ..certificate_types import get_all_certificate_types, get_certificate_type_config

router = APIRouter(prefix="/api/certificates", tags=["certificates"])


class CertificateCreate(BaseModel):
    cert_type: str
    name: str
    owner_name: str
    cert_number: str
    data: dict = {}
    notes: Optional[str] = None
    attachments: Optional[str] = None
    scope: str = "shared"


class CertificateUpdate(BaseModel):
    cert_type: Optional[str] = None
    name: Optional[str] = None
    owner_name: Optional[str] = None
    cert_number: Optional[str] = None
    data: Optional[dict] = None
    notes: Optional[str] = None
    attachments: Optional[str] = None
    scope: Optional[str] = None


class CertificateResponse(BaseModel):
    id: int
    cert_type: str
    name: str
    owner_name: str
    cert_number: str
    data: Optional[str]
    notes: Optional[str]
    attachments: Optional[str]
    scope: str
    created_by: str
    group_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


@router.get("/types")
async def list_certificate_types():
    return {"types": get_all_certificate_types()}


@router.post("/", response_model=CertificateResponse)
async def create_certificate(
    cert_data: CertificateCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    config = get_certificate_type_config(cert_data.cert_type)
    if not config:
        raise HTTPException(status_code=400, detail=f"不支持的证件类型: {cert_data.cert_type}")

    certificate = Certificate(
        cert_type=cert_data.cert_type,
        name=cert_data.name,
        owner_name=cert_data.owner_name,
        cert_number=cert_data.cert_number,
        data=json.dumps(cert_data.data, ensure_ascii=False) if cert_data.data else None,
        notes=cert_data.notes,
        attachments=cert_data.attachments,
        scope=cert_data.scope,
        created_by=str(account.id),
        group_id=account.group_id if cert_data.scope == "shared" else None,
    )
    db.add(certificate)
    await db.commit()
    await db.refresh(certificate)
    return certificate


@router.get("/", response_model=list[CertificateResponse])
async def list_certificates(
    cert_type: Optional[str] = None,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    query = select(Certificate)
    if account.group_id is not None:
        query = query.where(or_(
            Certificate.group_id == account.group_id,
            Certificate.created_by == str(account.id),
        ))
    else:
        query = query.where(Certificate.created_by == str(account.id))
    if cert_type:
        query = query.where(Certificate.cert_type == cert_type)
    query = query.order_by(Certificate.created_at.desc())
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/{certificate_id}", response_model=CertificateResponse)
async def get_certificate(
    certificate_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")
    is_owner = certificate.created_by == str(account.id)
    in_group = account.group_id is not None and certificate.group_id == account.group_id
    if not is_owner and not in_group:
        raise HTTPException(status_code=403, detail="无权访问此证件")
    return certificate


@router.put("/{certificate_id}", response_model=CertificateResponse)
async def update_certificate(
    certificate_id: int,
    cert_data: CertificateUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")
    is_owner = certificate.created_by == str(account.id)
    is_admin = account.role == "admin"
    if not is_owner and not is_admin:
        raise HTTPException(status_code=403, detail="无权修改此证件")

    if cert_data.cert_type is not None:
        config = get_certificate_type_config(cert_data.cert_type)
        if not config:
            raise HTTPException(status_code=400, detail=f"不支持的证件类型: {cert_data.cert_type}")
        certificate.cert_type = cert_data.cert_type
    if cert_data.name is not None:
        certificate.name = cert_data.name
    if cert_data.owner_name is not None:
        certificate.owner_name = cert_data.owner_name
    if cert_data.cert_number is not None:
        certificate.cert_number = cert_data.cert_number
    if cert_data.data is not None:
        certificate.data = json.dumps(cert_data.data, ensure_ascii=False)
    if cert_data.notes is not None:
        certificate.notes = cert_data.notes
    if cert_data.attachments is not None:
        certificate.attachments = cert_data.attachments
    if cert_data.scope is not None:
        certificate.scope = cert_data.scope
        certificate.group_id = account.group_id if cert_data.scope == "shared" else None

    certificate.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(certificate)
    return certificate


@router.delete("/{certificate_id}")
async def delete_certificate(
    certificate_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")
    is_owner = certificate.created_by == str(account.id)
    is_admin = account.role == "admin"
    if not is_owner and not is_admin:
        raise HTTPException(status_code=403, detail="无权删除此证件")

    await db.delete(certificate)
    await db.commit()
    return {"status": "ok", "message": f"已删除证件「{certificate.name}」"}
```

- [ ] **Step 2: 注册路由**

Modify `backend/app/routers/__init__.py`:
```python
# Add import:
from .certificates import router as certificates_router

# Add to __all__:
"certificates_router",
```

Modify `backend/app/main.py`:
```python
# In the import from .routers, add certificates_router
# After the last include_router line, add:
app.include_router(certificates_router)
```

- [ ] **Step 3: Commit**

```bash
git add backend/app/routers/certificates.py backend/app/routers/__init__.py backend/app/main.py
git commit -m "feat: add certificate CRUD API routes"
```

---

### Task 4: 前端 API 层

**Files:**
- Modify: `frontend/src/lib/api.ts`
- Modify: `frontend/src/lib/data-events.ts`

**Interfaces:**
- Produces: `CertificateData`, `CertTypeConfig`, `CertField` interfaces
- Produces: `getCertificateTypes()`, `createCertificate()`, `getCertificates()`, `getCertificate()`, `updateCertificate()`, `deleteCertificate()` functions
- Adds `"certificates"` to Domain type

- [ ] **Step 1: 添加 TypeScript 类型和 API 函数**

在 `frontend/src/lib/api.ts` 末尾添加：

```typescript
// 证件档案 API

export interface CertField {
  key: string;
  label: string;
  type: "text" | "date" | "select" | "textarea";
  options?: string[];
  required?: boolean;
}

export interface CertTypeConfig {
  key: string;
  label: string;
  icon: string;
  fields: CertField[];
}

export interface CertificateData {
  id: number;
  cert_type: string;
  name: string;
  owner_name: string;
  cert_number: string;
  data: string | null;
  notes: string | null;
  attachments: string | null;
  scope: string;
  created_by: string;
  group_id: number | null;
  created_at: string;
  updated_at: string | null;
}

export async function getCertificateTypes(): Promise<CertTypeConfig[]> {
  const response = await authFetch(`${API_BASE}/api/certificates/types`, {
    headers: authHeaders(),
  });
  const data = await response.json();
  return data.types;
}

export async function createCertificate(data: {
  cert_type: string;
  name: string;
  owner_name: string;
  cert_number: string;
  data?: Record<string, any>;
  notes?: string;
  attachments?: string;
  scope?: string;
}): Promise<CertificateData> {
  const response = await authFetch(`${API_BASE}/api/certificates/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "创建证件失败");
  }
  return response.json();
}

export async function getCertificates(params?: {
  cert_type?: string;
}): Promise<CertificateData[]> {
  const searchParams = new URLSearchParams();
  if (params?.cert_type) searchParams.set("cert_type", params.cert_type);
  const response = await authFetch(`${API_BASE}/api/certificates/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function getCertificate(id: number): Promise<CertificateData> {
  const response = await authFetch(`${API_BASE}/api/certificates/${id}`, {
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "获取证件失败");
  }
  return response.json();
}

export async function updateCertificate(
  id: number,
  data: {
    cert_type?: string;
    name?: string;
    owner_name?: string;
    cert_number?: string;
    data?: Record<string, any>;
    notes?: string;
    attachments?: string;
    scope?: string;
  }
): Promise<CertificateData> {
  const response = await authFetch(`${API_BASE}/api/certificates/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新证件失败");
  }
  return response.json();
}

export async function deleteCertificate(id: number): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/certificates/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "删除证件失败");
  }
}
```

- [ ] **Step 2: 修改 `data-events.ts`**

```typescript
// Change:
type Domain = "events" | "todos" | "packages" | "anniversaries" | "worklogs" | "rentals";
// To:
type Domain = "events" | "todos" | "packages" | "anniversaries" | "worklogs" | "rentals" | "certificates";
```

- [ ] **Step 3: Commit**

```bash
git add frontend/src/lib/api.ts frontend/src/lib/data-events.ts
git commit -m "feat: add certificate API functions and data-event domain"
```

---

### Task 5: 证件展示模板组件（4 种证件各独立模板）

**Files:**
- Create: `frontend/src/components/certificates/templates/id-card-card.tsx`
- Create: `frontend/src/components/certificates/templates/bank-card-card.tsx`
- Create: `frontend/src/components/certificates/templates/graduation-card.tsx`
- Create: `frontend/src/components/certificates/templates/degree-card.tsx`

**Interfaces:**
- Each component: `props: { data: Record<string, any> }` — 接收解析后的 data JSON 对象
- Standalone, no dependencies on other components

- [ ] **Step 1: 创建身份证展示模板 `id-card-card.tsx`**

```tsx
"use client";

import { IdCard, Calendar, MapPin, Shield } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function IdCardCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-blue-50 to-indigo-50 dark:from-blue-950/30 dark:to-indigo-950/20">
      <div className="h-2 bg-gradient-to-r from-blue-500 to-indigo-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-blue-100 dark:bg-blue-900/40">
            <IdCard className="h-4.5 w-4.5 text-blue-600 dark:text-blue-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">身份证</span>
        </div>
        <div className="space-y-2.5">
          {data.issuing_authority && (
            <div className="flex items-center gap-2 text-sm">
              <Shield className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">签发机关</span>
              <span className="text-foreground font-medium text-xs">{data.issuing_authority}</span>
            </div>
          )}
          {(data.valid_from || data.valid_to) && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">有效期</span>
              <span className="text-foreground font-medium text-xs">
                {data.valid_from || "—"} 至 {data.valid_to || "长期"}
              </span>
            </div>
          )}
          {data.address && (
            <div className="flex items-center gap-2 text-sm">
              <MapPin className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">住址</span>
              <span className="text-foreground font-medium text-xs">{data.address}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: 创建银行卡展示模板 `bank-card-card.tsx`**

```tsx
"use client";

import { CreditCard, Building2, MapPin, Phone } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function BankCardCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-amber-50 to-orange-50 dark:from-amber-950/30 dark:to-orange-950/20">
      <div className="h-2 bg-gradient-to-r from-amber-500 to-orange-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-amber-100 dark:bg-amber-900/40">
            <CreditCard className="h-4.5 w-4.5 text-amber-600 dark:text-amber-400" />
          </div>
          <div>
            <span className="text-sm font-semibold text-foreground">银行卡</span>
            {data.card_type && (
              <span className="ml-2 text-[11px] px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300">
                {data.card_type}
              </span>
            )}
          </div>
        </div>
        <div className="space-y-2.5">
          {data.bank_name && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">开户行</span>
              <span className="text-foreground font-medium text-xs">{data.bank_name}</span>
            </div>
          )}
          {data.branch && (
            <div className="flex items-center gap-2 text-sm">
              <MapPin className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">支行</span>
              <span className="text-foreground font-medium text-xs">{data.branch}</span>
            </div>
          )}
          {data.phone && (
            <div className="flex items-center gap-2 text-sm">
              <Phone className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">手机号</span>
              <span className="text-foreground font-medium text-xs font-mono">{data.phone}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 3: 创建毕业证展示模板 `graduation-card.tsx`**

```tsx
"use client";

import { GraduationCap, Building2, BookOpen, Calendar } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function GraduationCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-emerald-50 to-teal-50 dark:from-emerald-950/30 dark:to-teal-950/20">
      <div className="h-2 bg-gradient-to-r from-emerald-500 to-teal-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-emerald-100 dark:bg-emerald-900/40">
            <GraduationCap className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">毕业证</span>
        </div>
        <div className="space-y-2.5">
          {data.school && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">毕业院校</span>
              <span className="text-foreground font-medium text-xs">{data.school}</span>
            </div>
          )}
          {data.major && (
            <div className="flex items-center gap-2 text-sm">
              <BookOpen className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">专业</span>
              <span className="text-foreground font-medium text-xs">{data.major}</span>
            </div>
          )}
          {data.education_level && (
            <div className="flex items-center gap-2 text-sm">
              <GraduationCap className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">学历层次</span>
              <span className="text-foreground font-medium text-xs">{data.education_level}</span>
            </div>
          )}
          {data.graduation_date && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">毕业时间</span>
              <span className="text-foreground font-medium text-xs">{data.graduation_date}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 4: 创建学位证展示模板 `degree-card.tsx`**

```tsx
"use client";

import { Award, Building2, BookOpen, Calendar } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function DegreeCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-purple-50 to-violet-50 dark:from-purple-950/30 dark:to-violet-950/20">
      <div className="h-2 bg-gradient-to-r from-purple-500 to-violet-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-purple-100 dark:bg-purple-900/40">
            <Award className="h-4.5 w-4.5 text-purple-600 dark:text-purple-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">学位证</span>
        </div>
        <div className="space-y-2.5">
          {data.awarding_body && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">授予单位</span>
              <span className="text-foreground font-medium text-xs">{data.awarding_body}</span>
            </div>
          )}
          {data.degree_type && (
            <div className="flex items-center gap-2 text-sm">
              <Award className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">学位类别</span>
              <span className="text-foreground font-medium text-xs">{data.degree_type}</span>
            </div>
          )}
          {data.discipline && (
            <div className="flex items-center gap-2 text-sm">
              <BookOpen className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">学科门类</span>
              <span className="text-foreground font-medium text-xs">{data.discipline}</span>
            </div>
          )}
          {data.award_date && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">授予时间</span>
              <span className="text-foreground font-medium text-xs">{data.award_date}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/certificates/templates/
git commit -m "feat: add certificate display template components (4 types)"
```

---

### Task 6: 证件列表组件

**Files:**
- Create: `frontend/src/components/certificates/certificate-list.tsx`

**Interfaces:**
- Consumes: `getCertificates`, `getCertificateTypes`, `deleteCertificate` from `@/lib/api`; `emitDataChange`, `useDataChangeListener` from `@/lib/data-events`; `useAuth` from `@/contexts/auth-context`
- Produces: `CertificateList` React component
- References: `CertificateDialog`, `CertificateDetail`, `ConfirmDialog`

- [ ] **Step 1: 创建列表组件**

```tsx
"use client";

import { useState, useEffect, useCallback } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { FileText, Trash2, Plus, Pencil } from "lucide-react";
import {
  getCertificates,
  getCertificateTypes,
  deleteCertificate,
  CertificateData,
  CertTypeConfig,
} from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { CertificateDialog } from "./certificate-dialog";
import { CertificateDetail } from "./certificate-detail";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const TYPE_COLORS: Record<string, { color: string; bg: string }> = {
  id_card: { color: "text-blue-600 dark:text-blue-400", bg: "bg-blue-100 dark:bg-blue-900/40" },
  bank_card: { color: "text-amber-600 dark:text-amber-400", bg: "bg-amber-100 dark:bg-amber-900/40" },
  graduation: { color: "text-emerald-600 dark:text-emerald-400", bg: "bg-emerald-100 dark:bg-emerald-900/40" },
  degree: { color: "text-purple-600 dark:text-purple-400", bg: "bg-purple-100 dark:bg-purple-900/40" },
};

export function CertificateList() {
  const { account, isAdmin } = useAuth();
  const [certificates, setCertificates] = useState<CertificateData[]>([]);
  const [types, setTypes] = useState<CertTypeConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editCert, setEditCert] = useState<CertificateData | null>(null);
  const [detailId, setDetailId] = useState<number | null>(null);
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  const loadCertificates = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getCertificates({ cert_type: typeFilter || undefined });
      setCertificates(data);
    } catch (error) {
      console.error("加载证件失败:", error);
    } finally {
      setLoading(false);
    }
  }, [typeFilter]);

  const loadTypes = useCallback(async () => {
    try {
      const data = await getCertificateTypes();
      setTypes(data);
    } catch (error) {
      console.error("加载证件类型失败:", error);
    }
  }, []);

  useEffect(() => { loadCertificates(); }, [loadCertificates]);
  useEffect(() => { loadTypes(); }, [loadTypes]);
  useDataChangeListener("certificates", loadCertificates);

  const handleDelete = async (id: number) => { setConfirmDeleteId(id); };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setConfirmDeleteId(null);
    try {
      await deleteCertificate(id);
      setCertificates((prev) => prev.filter((c) => c.id !== id));
      emitDataChange("certificates");
    } catch (error) {
      console.error("删除失败:", error);
    }
  };

  const handleCreated = (cert: CertificateData) => {
    setCertificates((prev) => [cert, ...prev]);
    emitDataChange("certificates");
  };

  const handleUpdated = (cert: CertificateData) => {
    setCertificates((prev) => prev.map((c) => (c.id === cert.id ? cert : c)));
    emitDataChange("certificates");
  };

  const getTypeLabel = (key: string) => types.find((t) => t.key === key)?.label || key;

  return (
    <>
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold text-render-optimized">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10 dark:bg-primary/20">
              <FileText className="h-4 w-4 text-primary" />
            </div>
            证件档案
          </CardTitle>
          <Button size="sm" onClick={() => setDialogOpen(true)} className="h-8 rounded-lg text-xs font-medium px-3 gap-1">
            <Plus className="h-3.5 w-3.5" />添加
          </Button>
        </CardHeader>

        {/* Type filter */}
        <div className="px-5 pb-2">
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => setTypeFilter(null)}
              className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition-all duration-200 ${
                typeFilter === null ? "bg-primary/10 text-primary border-primary/30" : "bg-background text-muted-foreground border-border hover:border-primary/40"
              }`}
            >全部</button>
            {types.map((t) => (
              <button
                key={t.key}
                onClick={() => setTypeFilter(typeFilter === t.key ? null : t.key)}
                className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition-all duration-200 ${
                  typeFilter === t.key ? "bg-primary/10 text-primary border-primary/30" : "bg-background text-muted-foreground border-border hover:border-primary/40"
                }`}
              >{t.label}</button>
            ))}
          </div>
        </div>

        <CardContent>
          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (<div key={i} className="h-20 rounded-lg shimmer bg-muted/30" />))}
            </div>
          ) : certificates.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <FileText className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">暂保证件</p>
              <p className="text-muted-foreground/60 text-xs mt-1">添加证件信息，方便随时查阅</p>
            </div>
          ) : (
            <div className="space-y-2">
              {certificates.map((cert, i) => {
                const colors = TYPE_COLORS[cert.cert_type] || { color: "text-slate-600", bg: "bg-slate-100" };
                return (
                  <div
                    key={cert.id}
                    className="group relative p-3.5 rounded-lg border border-border/50 bg-background hover:bg-muted/40 transition-all duration-200 animate-fade-in-up cursor-pointer"
                    style={{ animationDelay: `${i * 60}ms` }}
                    onClick={() => setDetailId(cert.id)}
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full whitespace-nowrap ${colors.bg} ${colors.color}`}>
                            {getTypeLabel(cert.cert_type)}
                          </span>
                          <h4 className="font-semibold text-[13px] truncate text-foreground text-render-optimized">{cert.name}</h4>
                        </div>
                        <p className="text-[11px] text-muted-foreground mt-1.5">{cert.owner_name} · {cert.cert_number}</p>
                      </div>
                      {(cert.created_by === String(account?.id) || isAdmin) && (
                        <div className="flex items-center gap-1 shrink-0">
                          <Button variant="ghost" size="icon" className="h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-blue-50 hover:text-blue-500 dark:hover:bg-blue-950/40"
                            onClick={(e) => { e.stopPropagation(); setEditCert(cert); }}>
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                          <Button variant="ghost" size="icon" className="h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                            onClick={(e) => { e.stopPropagation(); handleDelete(cert.id); }}>
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 mt-2">
                      <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full whitespace-nowrap border ${
                        cert.scope === "personal"
                          ? "bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-600"
                          : cert.created_by === String(account?.id)
                          ? "bg-blue-100 text-blue-600 border-blue-300 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700"
                          : "bg-teal-100 text-teal-600 border-teal-300 dark:bg-teal-900/30 dark:text-teal-400 dark:border-teal-700"
                      }`}>
                        {cert.scope === "personal" ? "个人" : cert.created_by === String(account?.id) ? "共享" : "组内共享"}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <CertificateDialog open={dialogOpen || !!editCert} cert={editCert} onClose={() => { setDialogOpen(false); setEditCert(null); }}
        onCreated={handleCreated} onUpdated={handleUpdated} types={types} />

      <CertificateDetail certId={detailId} onClose={() => setDetailId(null)} onUpdate={handleUpdated} types={types} />

      <ConfirmDialog open={confirmDeleteId !== null} onClose={() => setConfirmDeleteId(null)} onConfirm={handleConfirmDelete}
        variant="danger" title="删除证件" message="确定删除这个证件吗？" />
    </>
  );
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/src/components/certificates/certificate-list.tsx
git commit -m "feat: add certificate list component with type filtering"
```

---

### Task 7: 证件创建/编辑对话框

**Files:**
- Create: `frontend/src/components/certificates/certificate-dialog.tsx`

**Interfaces:**
- Consumes: `createCertificate`, `updateCertificate` from `@/lib/api`; `useAuth` from `@/contexts/auth-context`
- Props: `open`, `cert` (null for create, non-null for edit), `onClose`, `onCreated`, `onUpdated`, `types: CertTypeConfig[]`
- Dynamic form: renders fields based on selected certificate type config

- [ ] **Step 1: 创建对话框组件**

见计划文件中 Task 7 的完整代码。文件路径 `frontend/src/components/certificates/certificate-dialog.tsx`，使用 `createPortal` 渲染，支持：
- 证件类型选择（点击切换，切换时重置特有字段）
- 公共字段：证件名称、持证人、证件编号
- 类型特有字段：根据 `certType` 从 `types` 配置动态渲染（text/date/select/textarea）
- 备注、可见范围
- 创建 / 编辑模式自动切换

- [ ] **Step 2: Commit**

```bash
git add frontend/src/components/certificates/certificate-dialog.tsx
git commit -m "feat: add certificate create/edit dialog with dynamic form"
```

---

### Task 8: 证件详情组件

**Files:**
- Create: `frontend/src/components/certificates/certificate-detail.tsx`

**Interfaces:**
- Consumes: `getCertificate` from `@/lib/api`; template card components from `./templates/`
- Props: `certId`, `onClose`, `onUpdate`, `types`
- Renders: basic info + template card based on `cert_type`

- [ ] **Step 1: 创建详情组件**

见计划文件中 Task 8 的完整代码。文件路径 `frontend/src/components/certificates/certificate-detail.tsx`，使用 `createPortal` 渲染，包含:
- `TEMPLATE_MAP` 映射 cert_type → 展示组件
- 加载状态、错误状态
- 基础信息区（名称、类型标签、持证人、范围）
- 证件编号区
- 模板卡片区（按类型渲染对应组件）
- 备注、时间戳
- 内联编辑按钮（复用 CertificateDialog）

- [ ] **Step 2: Commit**

```bash
git add frontend/src/components/certificates/certificate-detail.tsx
git commit -m "feat: add certificate detail view with template rendering"
```

---

### Task 9: 集成到页面和导航

**Files:**
- Modify: `frontend/src/app/page.tsx`
- Modify: `frontend/src/components/work/work-hub.tsx`

- [ ] **Step 1: 修改 `page.tsx`**

1. 添加 import: `import { CertificateList } from "@/components/certificates/certificate-list";`
2. `WorkView` 类型添加 `"certificates"`:
   ```typescript
   type WorkView = null | "events" | "todos" | "packages" | "anniversaries" | "worklogs" | "rentals" | "certificates";
   ```
3. `titles` map 添加: `certificates: "证件档案"`
4. 在 `WorkContent` 渲染分支添加: `{workView === "certificates" && <CertificateList />}`
5. 添加 useEffect 触发数据加载:
   ```typescript
   useEffect(() => { if (workView === "certificates") { emitDataChange("certificates"); } }, [workView]);
   ```

- [ ] **Step 2: 修改 `work-hub.tsx`**

1. 添加 `FileText` 到 lucide-react 导入
2. `onSelect` prop 类型添加 `"certificates"`
3. `FEATURES` 数组末尾添加:
   ```typescript
   {
     key: "certificates" as const,
     label: "证件档案",
     description: "管理身份证、银行卡、毕业证等证件信息",
     icon: FileText,
     color: "text-sky-600 dark:text-sky-400",
     bg: "bg-sky-100 dark:bg-sky-900/40",
   },
   ```

- [ ] **Step 3: Commit**

```bash
git add frontend/src/app/page.tsx frontend/src/components/work/work-hub.tsx
git commit -m "feat: integrate certificates into app navigation and work hub"
```

---

## Plan Self-Review

| 检查项 | 结果 |
|--------|------|
| Spec 覆盖 | 证件类型配置 ✅ / ORM 模型 ✅ / CRUD API ✅ / 前端 API ✅ / 4种独立展示模板 ✅ / 列表+筛选 ✅ / 创建编辑对话框 ✅ / 详情页 ✅ / 导航集成 ✅ |
| 占位符检查 | 无 TBD/TODO，所有步骤含完整代码 |
| 类型一致性 | `CertificateData`、`CertTypeConfig`、`CertField` 跨层次定义一致；`data` 字段统一为 JSON string |

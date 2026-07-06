"""证件档案 API 路由"""

import json
import os
import uuid
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Certificate
from ..models.account import Account
from ..auth import get_current_account
from ..certificate_types import get_all_certificate_types, get_certificate_type_config
from ..config import get_settings

router = APIRouter(prefix="/api/certificates", tags=["certificates"])


class CertificateCreate(BaseModel):
    cert_type: str
    name: str
    owner_name: str
    cert_number: str
    data: dict = {}
    notes: Optional[str] = None
    attachments: Optional[str] = None


class CertificateUpdate(BaseModel):
    cert_type: Optional[str] = None
    name: Optional[str] = None
    owner_name: Optional[str] = None
    cert_number: Optional[str] = None
    data: Optional[dict] = None
    notes: Optional[str] = None
    attachments: Optional[str] = None


class CertificateResponse(BaseModel):
    id: int
    cert_type: str
    name: str
    owner_name: str
    cert_number: str
    data: Optional[str]
    notes: Optional[str]
    attachments: Optional[str]
    scope: str = "personal"
    created_by: str
    group_id: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


@router.get("/types")
async def list_certificate_types():
    """获取所有证件类型配置"""
    return {"types": get_all_certificate_types()}


@router.post("/", response_model=CertificateResponse)
async def create_certificate(
    cert_data: CertificateCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建证件"""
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
        created_by=str(account.id),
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
    """获取证件列表（仅自己创建的）"""
    query = select(Certificate).where(Certificate.created_by == str(account.id))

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
    """获取证件详情"""
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")

    if certificate.created_by != str(account.id):
        raise HTTPException(status_code=403, detail="无权访问此证件")

    return certificate


@router.put("/{certificate_id}", response_model=CertificateResponse)
async def update_certificate(
    certificate_id: int,
    cert_data: CertificateUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """修改证件"""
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
    """删除证件"""
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")

    is_owner = certificate.created_by == str(account.id)
    is_admin = account.role == "admin"
    if not is_owner and not is_admin:
        raise HTTPException(status_code=403, detail="无权删除此证件")

    # 删除关联的照片文件
    photo_dir = _get_photo_dir(certificate_id)
    if photo_dir.exists():
        shutil.rmtree(photo_dir)

    await db.delete(certificate)
    await db.commit()
    return {"status": "ok", "message": f"已删除证件「{certificate.name}」"}


# ── 照片管理 ────────────────────────────────────────────────────────────

def _get_photo_dir(certificate_id: int) -> Path:
    """获取证件照片存储目录"""
    settings = get_settings()
    return Path(settings.FILES_DIR) / "certificate_photos" / str(certificate_id)


@router.post("/{certificate_id}/photos")
async def upload_photos(
    certificate_id: int,
    files: list[UploadFile] = File(...),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """上传证件照片"""
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")

    if certificate.created_by != str(account.id) and account.role != "admin":
        raise HTTPException(status_code=403, detail="无权上传照片")

    # 确保目录存在
    photo_dir = _get_photo_dir(certificate_id)
    photo_dir.mkdir(parents=True, exist_ok=True)

    # 解析现有附件列表
    existing = []
    if certificate.attachments:
        try:
            existing = json.loads(certificate.attachments)
        except json.JSONDecodeError:
            existing = []

    # 允许的图片类型
    ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
    MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

    saved_files = []
    for file in files:
        if not file.filename:
            continue
        # 验证文件扩展名
        ext = Path(file.filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型: {ext}，仅支持 {', '.join(ALLOWED_EXTENSIONS)}"
            )
        if not ext:
            ext = ".jpg"

        # 读取并验证文件大小
        content = await file.read()
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"文件过大（{len(content) / 1024 / 1024:.1f}MB），最大允许 10MB"
            )

        # 生成唯一文件名
        unique_name = f"{uuid.uuid4().hex}{ext}"
        file_path = photo_dir / unique_name
        file_path.write_bytes(content)
        saved_files.append(unique_name)

    existing.extend(saved_files)
    certificate.attachments = json.dumps(existing, ensure_ascii=False)
    certificate.updated_at = datetime.now(timezone.utc)
    await db.commit()

    return {"status": "ok", "files": saved_files, "all": existing}


@router.get("/photos/{certificate_id}/{filename}")
async def get_photo(
    certificate_id: int,
    filename: str,
    token: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """获取证件照片（支持 ?token= 用于 img 标签）"""
    # 验证 token
    if not token:
        raise HTTPException(status_code=401, detail="未提供认证令牌")
    result = await db.execute(select(Account).where(Account.token == token))
    account = result.scalar_one_or_none()
    if not account:
        raise HTTPException(status_code=401, detail="无效的认证令牌")

    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")

    if certificate.created_by != str(account.id):
        raise HTTPException(status_code=403, detail="无权查看照片")

    # 防止路径遍历攻击：仅使用文件名部分，拒绝包含路径分隔符的文件名
    safe_filename = Path(filename).name
    if safe_filename != filename:
        raise HTTPException(status_code=400, detail="无效的文件名")
    file_path = _get_photo_dir(certificate_id) / safe_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="照片不存在")

    return FileResponse(file_path)


@router.delete("/{certificate_id}/photos/{filename}")
async def delete_photo(
    certificate_id: int,
    filename: str,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除证件照片"""
    certificate = await db.get(Certificate, certificate_id)
    if not certificate:
        raise HTTPException(status_code=404, detail="证件不存在")

    if certificate.created_by != str(account.id) and account.role != "admin":
        raise HTTPException(status_code=403, detail="无权删除照片")

    # 删除文件
    file_path = _get_photo_dir(certificate_id) / filename
    if file_path.exists():
        file_path.unlink()

    # 更新附件列表
    existing = []
    if certificate.attachments:
        try:
            existing = json.loads(certificate.attachments)
        except json.JSONDecodeError:
            existing = []
    existing = [f for f in existing if f != filename]
    certificate.attachments = json.dumps(existing, ensure_ascii=False) if existing else None
    certificate.updated_at = datetime.now(timezone.utc)
    await db.commit()

    # 如果目录为空则删除
    photo_dir = _get_photo_dir(certificate_id)
    try:
        if photo_dir.exists() and not any(photo_dir.iterdir()):
            photo_dir.rmdir()
    except OSError:
        pass

    return {"status": "ok", "message": f"已删除照片 {filename}"}

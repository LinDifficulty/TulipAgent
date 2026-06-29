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
    """获取证件列表（支持按类型筛选）"""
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
    """获取证件详情"""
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
    """删除证件"""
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

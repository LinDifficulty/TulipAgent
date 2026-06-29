# 证件档案功能 — 设计文档

**日期:** 2026-06-29
**版本:** 1.0
**状态:** 设计完成

---

## 1. 概述

为 TulipAgent 添加"证件档案"功能，用于管理和查看各类证件信息。支持身份证、银行卡、毕业证、学位证等类型，每种证件类型拥有独立的录入字段和展示模板，不共用统一模板。

## 2. 证件类型

系统预定义，由开发者通过配置文件管理。初始支持 4 种类型：

| 类型 key | 名称 | 核心字段 |
|----------|------|----------|
| `id_card` | 身份证 | 姓名、身份证号、签发机关、有效期、住址 |
| `bank_card` | 银行卡 | 卡号、开户行、卡类型、支行、预留手机号 |
| `graduation` | 毕业证 | 证书编号、学校、专业、学历层次、毕业时间 |
| `degree` | 学位证 | 证书编号、授予单位、学位类别、学科门类、授予时间 |

后续新增类型只需在配置文件中添加条目 + 创建对应前端展示模板组件。

## 3. 数据模型

单表 `certificates`，公共字段 + `data` JSON 存储类型特有字段：

```
certificates
├── id: int (PK, autoincrement)
├── cert_type: str          — 证件类型 (id_card/bank_card/graduation/degree)
├── name: str               — 证件名称/描述
├── owner_name: str          — 持证人/所有人姓名
├── cert_number: str         — 证件编号
├── data: JSON (Text)        — 类型特有字段
├── notes: str?              — 备注
├── attachments: str?        — 附件路径 (JSON数组字符串)
├── scope: str               — 可见范围 (personal/shared)
├── created_by: str          — 创建者 account_id
├── group_id: int?           — 所属群组
├── created_at: datetime
└── updated_at: datetime?
```

### 各类证件 data 字段定义

**身份证 (id_card):**
```json
{
  "issuing_authority": "xx公安局",
  "valid_from": "2020-01-01",
  "valid_to": "2040-01-01",
  "address": "xx省xx市xx区"
}
```

**银行卡 (bank_card):**
```json
{
  "bank_name": "中国工商银行",
  "card_type": "借记卡",
  "branch": "xx支行",
  "phone": "138xxxx"
}
```

**毕业证 (graduation):**
```json
{
  "school": "xx大学",
  "major": "计算机科学",
  "education_level": "本科",
  "graduation_date": "2020-06-30"
}
```

**学位证 (degree):**
```json
{
  "awarding_body": "xx大学",
  "degree_type": "学士",
  "discipline": "工学",
  "award_date": "2020-06-30"
}
```

## 4. 后端架构

### 文件清单

| 操作 | 文件 | 说明 |
|------|------|------|
| 新增 | `backend/app/certificate_types.py` | 证件类型配置常量 |
| 新增 | `backend/app/models/certificate.py` | ORM 模型 |
| 新增 | `backend/app/routers/certificates.py` | CRUD 路由 + Pydantic Schema |
| 修改 | `backend/app/models/__init__.py` | 注册模型 |
| 修改 | `backend/app/routers/__init__.py` | 注册路由 |
| 修改 | `backend/app/main.py` | include_router |

### API 端点

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/certificates/types` | 获取证件类型配置列表 |
| POST | `/api/certificates/` | 创建证件 |
| GET | `/api/certificates/` | 列表（支持 type 筛选） |
| GET | `/api/certificates/{id}` | 详情 |
| PUT | `/api/certificates/{id}` | 更新 |
| DELETE | `/api/certificates/{id}` | 删除 |

### 认证与权限

遵循项目现有模式：
- 所有端点需要 Bearer Token 认证
- 读权限：同组成员或本人可见
- 写权限：仅本人或管理员

## 5. 前端架构

### 文件清单

| 操作 | 文件 | 说明 |
|------|------|------|
| 新增 | `components/certificates/certificate-list.tsx` | 列表（含类型筛选） |
| 新增 | `components/certificates/certificate-dialog.tsx` | 创建/编辑（动态表单） |
| 新增 | `components/certificates/certificate-detail.tsx` | 详情查看路由 |
| 新增 | `components/certificates/templates/id-card-card.tsx` | 身份证展示模板 |
| 新增 | `components/certificates/templates/bank-card-card.tsx` | 银行卡展示模板 |
| 新增 | `components/certificates/templates/graduation-card.tsx` | 毕业证展示模板 |
| 新增 | `components/certificates/templates/degree-card.tsx` | 学位证展示模板 |
| 新增 | `components/certificates/certificate-type-select.tsx` | 类型选择（创建时使用） |
| 修改 | `lib/api.ts` | API 函数 + TypeScript 类型 |
| 修改 | `lib/data-events.ts` | 添加 "certificates" domain |
| 修改 | `app/page.tsx` | 添加 certificates 视图 |
| 修改 | `components/work/work-hub.tsx` | 添加功能卡片 |

### 用户流程

1. 工作台 → 点击"证件档案"卡片
2. 进入证件列表：
   - 左侧显示证件类型筛选（全部/身份证/银行卡/毕业证/学位证）
   - 右侧显示对应证件卡片列表
3. 点击"添加证件"：
   - 先选择证件类型 → 每种类型展示各自的表单字段
   - 填写后保存
4. 点击某个证件 → 详情视图：
   - 按该类型的展示模板渲染（如身份证显示身份证样式卡片）
   - 右上角有编辑/删除按钮

### 数据类型与 API 接口 (TypeScript)

```typescript
interface CertField {
  key: string;
  label: string;
  type: "text" | "date" | "select" | "textarea";
  options?: string[];
  required?: boolean;
}

interface CertTypeConfig {
  key: string;
  label: string;
  icon: string;
  fields: CertField[];
}

interface CertificateData {
  id: number;
  cert_type: string;
  name: string;
  owner_name: string;
  cert_number: string;
  data: Record<string, any>;
  notes: string | null;
  attachments: string | null;
  scope: string;
  created_by: string;
  group_id: number | null;
  created_at: string;
  updated_at: string | null;
}
```

## 6. 自审

| 检查项 | 结果 |
|--------|------|
| 占位符/TODO | 无 |
| 内部一致性 | 前后端接口对齐 |
| 范围聚焦 | 单一功能，无需分解 |
| 歧义 | 所有字段定义明确 |

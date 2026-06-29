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

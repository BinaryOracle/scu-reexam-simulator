"""Validated WeChat contact fields shared by purchase and rebate request routes."""
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator, model_validator


class ContactDetails(BaseModel):
    model_config = ConfigDict(extra='forbid')
    contact_type: Literal['phone', 'wechat']
    contact: StrictStr = Field(min_length=1, max_length=80)

    @field_validator('contact')
    @classmethod
    def clean_contact(cls, value):
        if any(unicodedata.category(char).startswith('C') for char in value):
            raise ValueError('联系方式不能包含控制字符')
        value = value.strip()
        if not value or any(char.isspace() for char in value):
            raise ValueError('请输入完整的微信号或手机号，不要包含空白字符')
        return value

    @model_validator(mode='after')
    def phone_number(self):
        if self.contact_type == 'phone' and not re.fullmatch(r'(?:1\d{10}|\+[1-9]\d{6,14})', self.contact):
            raise ValueError('请输入 11 位手机号，海外手机号请带 + 国际区号')
        return self

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

SanctionStatus = Literal["SANCTIONED", "UNSANCTIONED", "IN_REVIEW"]
BillingCycle = Literal["MONTHLY", "QUARTERLY", "ANNUAL"]


class ApplicationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    category: str = Field(default="OTHER", min_length=2, max_length=64)
    publisher: str | None = Field(default=None, max_length=128)
    sanction_status: SanctionStatus = "IN_REVIEW"
    owner: str | None = Field(default=None, max_length=128)


class ApplicationRecord(BaseModel):
    id: UUID
    name: str
    provider: str
    category: str
    publisher: str | None
    sanction_status: SanctionStatus
    owner: str | None
    created_at: datetime


class SubscriptionCreate(BaseModel):
    plan: str = Field(min_length=1, max_length=128)
    cost_per_seat: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    billing_cycle: BillingCycle = "ANNUAL"
    renewal_date: date
    seats_purchased: int = Field(gt=0, le=100000)
    notice_days: int = Field(default=30, ge=0, le=365)


class SubscriptionRecord(SubscriptionCreate):
    id: UUID
    application_id: UUID
    status: str
    created_at: datetime


class LicenseAssignmentCreate(BaseModel):
    employee_number: str = Field(min_length=1, max_length=64)
    last_activity_at: datetime | None = None


class LicenseAssignmentRecord(BaseModel):
    id: UUID
    application_id: UUID
    application_name: str
    employee_number: str
    department: str
    last_activity_at: datetime | None
    status: str
    created_at: datetime


class SpendRecordCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    recorded_on: date
    source: str = Field(default="MANUAL", min_length=2, max_length=64)
    department: str | None = Field(default=None, max_length=128)


class SpendRecordItem(BaseModel):
    id: UUID
    amount: Decimal
    currency: str
    recorded_on: date
    source: str
    department: str | None


class ApplicationDetail(ApplicationRecord):
    subscriptions: list[SubscriptionRecord]
    licenses: list[LicenseAssignmentRecord]
    spend_records: list[SpendRecordItem]


class RenewalRecord(BaseModel):
    subscription_id: UUID
    application_id: UUID
    application_name: str
    plan: str
    cost_per_seat: Decimal
    currency: str
    renewal_date: date
    notice_date: date
    notice_days: int
    seats_purchased: int
    days_until_notice: int


class UnusedLicenseRecord(BaseModel):
    assignment_id: UUID
    application_id: UUID
    application_name: str
    employee_number: str
    department: str
    last_activity_at: datetime | None
    inactive_days: int | None
    cost_per_seat: Decimal
    currency: str
    potential_savings: Decimal


class SpendTotalByApplication(BaseModel):
    application: str
    currency: str
    total: Decimal


class SpendTotalByDepartment(BaseModel):
    department: str
    currency: str
    total: Decimal


class SpendSummary(BaseModel):
    by_application: list[SpendTotalByApplication]
    by_department: list[SpendTotalByDepartment]

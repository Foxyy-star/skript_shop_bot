from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict



class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    BOT_TOKEN: str = Field(min_length=1)
    ADMIN_IDS: Annotated[list[int], NoDecode] = Field(default_factory=list)
    ADMIN_ID: int | None = None

    CRYPTO_PAY_TOKEN: str = Field(min_length=1)
    CRYPTO_TESTNET: bool = True

    CURRENCY_MODE: Literal["RUB", "USDT"] = "RUB"
    MIN_DEPOSIT: Decimal = Decimal("100.00")
    MIN_WITHDRAW: Decimal = Decimal("200.00")

    PROTECT_CONTENT: bool = False
    SUPPORT_USERNAME: str = "@admin_support"
    MANUAL_PAYMENT_INSTRUCTIONS: str = (
        "Для оплаты картой РФ/СБП напишите менеджеру или нажмите "
        "«Я оплатил», чтобы отправить заявку на проверку."
    )
    MANUAL_PAYMENT_DETAILS: str = ""
    DATABASE_URL: str = "sqlite+aiosqlite:///./bot.db"

    @field_validator("ADMIN_IDS", mode="before")
    @classmethod
    def parse_admin_ids(cls, value: object) -> list[int]:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return [int(item) for item in value]
        if isinstance(value, int):
            return [value]
        if isinstance(value, str):
            try:
                return [
                    int(part.strip())
                    for part in value.split(",")
                    if part.strip()
                ]
            except ValueError as exc:
                raise ValueError(
                    "ADMIN_IDS должен содержать Telegram ID через запятую"
                ) from exc
        raise ValueError("Некорректное значение ADMIN_IDS")

    @model_validator(mode="after")
    def include_single_admin(self) -> "Settings":
        if self.ADMIN_ID is not None and self.ADMIN_ID not in self.ADMIN_IDS:
            self.ADMIN_IDS.append(self.ADMIN_ID)
        return self

    @field_validator("MIN_DEPOSIT", "MIN_WITHDRAW", mode="before")
    @classmethod
    def parse_positive_amount(cls, value: object) -> Decimal:
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError("Сумма должна быть числом") from exc

        if not amount.is_finite() or amount <= 0:
            raise ValueError("Сумма должна быть положительным числом")
        return amount.quantize(Decimal("0.01"))


settings = Settings()
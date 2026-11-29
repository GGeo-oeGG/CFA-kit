"""Универсальная обертка страницы.

Лежит в core, чтобы любой домен мог использовать её без импорта схем
другого домена.
"""

from pydantic import BaseModel


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int

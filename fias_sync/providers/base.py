from __future__ import annotations

from typing import Protocol, Sequence

from ..models import FiasFlat, HouseInfo, HouseQuery


class ProviderError(RuntimeError):
    pass


class AddressProvider(Protocol):
    name: str

    def find_house(self, query: HouseQuery) -> HouseInfo | None: ...

    def list_flats(
        self,
        house: HouseInfo,
        wanted: Sequence[str],
        include_parking: bool = False,
    ) -> list[FiasFlat]: ...


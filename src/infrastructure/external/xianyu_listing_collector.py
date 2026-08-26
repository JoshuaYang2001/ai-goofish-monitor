"""闲鱼单品采集适配器，仅使用项目已有的正常页面访问流程。"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from src.domain.models.listing_draft import SourceListing
from src.domain.models.shop_import import ShopCatalog, ShopCatalogItem
from src.scraper import scrape_item_by_id, scrape_shop_catalog


ALLOWED_HOSTS = {
    "goofish.com",
    "www.goofish.com",
    "2.taobao.com",
    "h5.m.goofish.com",
}


class InvalidXianyuUrlError(ValueError):
    pass


def extract_xianyu_item_id(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in ALLOWED_HOSTS:
        raise InvalidXianyuUrlError("请输入有效的闲鱼商品链接")
    query = parse_qs(parsed.query)
    candidates = query.get("id", []) + query.get("itemId", [])
    if not candidates:
        path_match = re.search(r"(?:item|detail)[/-](\d+)", parsed.path)
        candidates = [path_match.group(1)] if path_match else []
    item_id = str(candidates[0]).strip() if candidates else ""
    if not item_id.isdigit():
        raise InvalidXianyuUrlError("链接中未找到有效的闲鱼商品 ID")
    return item_id


def extract_xianyu_seller_id(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in ALLOWED_HOSTS:
        raise InvalidXianyuUrlError("请输入有效的闲鱼店铺链接")
    query = parse_qs(parsed.query)
    candidates = query.get("userId", []) + query.get("sellerId", [])
    seller_id = str(candidates[0]).strip() if candidates else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,128}", seller_id):
        raise InvalidXianyuUrlError("链接中未找到有效的闲鱼卖家 ID")
    return seller_id


class XianyuListingCollector:
    async def collect(self, url: str) -> SourceListing:
        item_id = extract_xianyu_item_id(url)
        result = await scrape_item_by_id(item_id)
        if not result:
            raise LookupError("商品不存在、已下架，或暂时无法读取")

        canonical_url = str(result.get("商品链接") or f"https://www.goofish.com/item?id={item_id}")
        seller_id = _optional_text(result.get("卖家 ID"))
        return SourceListing(
            source_url=canonical_url,
            source_item_id=item_id,
            source_seller_id=seller_id,
            source_seller_name=_optional_text(result.get("卖家昵称")),
            source_shop_url=_optional_text(result.get("卖家主页")),
            source_shop_name=_optional_text(result.get("卖家昵称")),
            title=str(result.get("商品标题") or ""),
            description=str(result.get("商品描述") or ""),
            price=_normalize_price(result.get("当前售价")),
            images=[str(value) for value in result.get("商品图片列表", []) if value],
            source_snapshot=dict(result),
        )


class XianyuShopCollector:
    async def collect(self, url: str) -> ShopCatalog:
        seller_id = extract_xianyu_seller_id(url)
        result = await scrape_shop_catalog(seller_id)
        shop_url = str(result.get("source_shop_url") or url)
        items: list[ShopCatalogItem] = []
        seen: set[str] = set()
        for raw in result.get("items", []):
            item_id = str(raw.get("商品ID") or "").strip()
            if not item_id.isdigit() or item_id in seen:
                continue
            seen.add(item_id)
            items.append(
                ShopCatalogItem(
                    source_item_id=item_id,
                    source_url=f"https://www.goofish.com/item?id={item_id}",
                    source_snapshot=dict(raw),
                )
            )
        return ShopCatalog(
            source_shop_url=shop_url,
            source_seller_id=seller_id,
            source_shop_name=_optional_text(result.get("source_shop_name")),
            items=items,
        )


def _optional_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_price(value) -> str | None:
    text = _optional_text(value)
    if text is None:
        return None
    return text.replace("¥", "").replace("￥", "").replace(",", "").strip()

"""Deterministic warehouse search and identity checks."""

import re
import unicodedata
from decimal import Decimal

FIELDS = {
    "sku": "仓内料号", "catalog_code": "C 编号", "name": "名称", "manufacturer": "品牌",
    "model": "型号", "footprint": "封装", "specs": "规格", "drawing": "图号版本", "aliases": "别名",
}
UNIT = re.compile(
    r"(?<![a-zA-Z0-9_.])([0-9]+(?:\.[0-9]+)?)\s*"
    r"((?:[pnumµμkKMgG]?[Ωω]|[mMkK]?(?i:ohms?)|[pnuµμm]?[Ff]|[mMkK]?[Vv]|[mM]?[Ww]|%|[kK])(?![a-zA-Z0-9]))"
)
PREFIX = {"p": -12, "n": -9, "u": -6, "µ": -6, "μ": -6, "m": -3, "k": 3, "K": 3, "M": 6, "g": 9, "G": 9}
TOKEN = re.compile(r"[a-z0-9]+(?:[-./_][a-z0-9]+)*|[^\W\d_a-z]+")
IMPERIAL_TO_METRIC = {
    "01005": "0402", "0201": "0603", "0402": "1005", "0603": "1608",
    "0805": "2012", "1206": "3216", "1210": "3225", "1812": "4532",
    "2010": "5025", "2512": "6432",
}


def normalize(value):
    return unicodedata.normalize("NFKC", value or "").replace("−", "-").replace("–", "-")


def terms(value):
    params = {}

    def parameter(match):
        number, unit = match.groups()
        tail = unit[-1].lower()
        if unit in ("k", "K"):
            dimension, prefix = "Ω", unit
        elif "ohm" in unit.lower():
            dimension, prefix = "Ω", unit[:unit.lower().index("ohm")]
        else:
            dimension = {"ω": "Ω", "f": "F", "v": "V", "w": "W", "%": "%"}[tail]
            prefix = unit[:-1]
        quantity = Decimal(number).scaleb(PREFIX.get(prefix, 0))
        params.setdefault(dimension, set()).add(quantity)
        return " "

    text = UNIT.sub(parameter, normalize(value))
    return TOKEN.findall(text.casefold()), params


def identity(value):
    return normalize(value).strip().casefold()


def footprint_relation(wanted, actual):
    def size(label):
        text = identity(label)
        codes = re.findall(r"(?<![0-9])[0-9]{4,5}(?![0-9])", text)
        if not codes:
            return "", False
        if re.search(r"英制|imperial|\binch\b", text):
            return IMPERIAL_TO_METRIC.get(codes[0], codes[0]), True
        if re.search(r"公制|metric", text):
            return codes[-1], True
        return codes[0], False

    if identity(wanted) == identity(actual):
        return "equal"
    required, required_scale = size(wanted)
    stocked, stocked_scale = size(actual)
    if not required or not stocked:
        return "different"
    if required_scale == stocked_scale:
        return "equal" if required_scale and required == stocked else "different"
    explicit, bare = (required, stocked) if required_scale else (stocked, required)
    return "review" if explicit in {bare, IMPERIAL_TO_METRIC.get(bare)} else "different"


def component_match(query, component, source=None):
    source = source or {}
    words, wanted = terms(query)
    evidence, conflicts, unknown = set(), [], []
    fields = {key: terms(component.get(key)) for key in FIELDS}
    for word in words:
        hits = [key for key, (tokens, _) in fields.items()
                if any((word == token if word.isdecimal() else word in token) for token in tokens)]
        if not hits:
            unknown.append(word)
        evidence.update(hits)
    for dimension, values in wanted.items():
        actual = set().union(*(params.get(dimension, set()) for _, params in fields.values()))
        if values <= actual:
            evidence.update(key for key, (_, params) in fields.items() if values & params.get(dimension, set()))
        elif actual:
            conflicts.append(f"{dimension} 参数不同")
        else:
            unknown.append(f"{dimension} 参数缺失")

    explicit = {key: identity(source.get(key)) for key in ("sku", "catalog_code", "model", "manufacturer", "footprint", "drawing")}
    exact = bool(identity(query) and identity(query) in {
        identity(component.get("sku")), identity(component.get("catalog_code")),
    })
    exact = exact or any(identity(component.get(key)) in words for key in ("sku", "catalog_code"))
    requested_codes = {word for word in words if re.fullmatch(r"c[0-9]+", word)}
    if requested_codes and identity(component.get("catalog_code")) and requested_codes != {identity(component["catalog_code"])}:
        conflicts.append("C 编号不同")
    exact = exact or bool(
        identity(component.get("manufacturer")) and identity(component.get("model"))
        and identity(query) == identity(f"{component['manufacturer']} {component['model']}")
    )
    for key, value in explicit.items():
        if not value:
            continue
        actual = identity(component.get(key))
        if key == "manufacturer":
            brand_value, brand_actual = value.split("(", 1)[0].strip(), actual.split("(", 1)[0].strip()
            if brand_value and brand_value == brand_actual:
                value = actual
        if key == "footprint":
            def substrate(label):
                return re.sub(r"[,，\s]+", "", label.replace("through hole", "插件"))

            if actual and substrate(value) == substrate(actual):
                value = actual
        relation = footprint_relation(value, actual) if key == "footprint" and actual else None
        if value == actual or relation == "equal":
            evidence.add(key)
            if key in ("sku", "catalog_code") or (key == "model" and explicit["manufacturer"]):
                exact = True
        elif relation == "review":
            unknown.append("须核对封装制式")
        elif actual:
            conflicts.append(f"{FIELDS[key]}不同")
        else:
            unknown.append(f"{FIELDS[key]}缺失")

    if not evidence and not exact:
        return None
    if unknown and not exact and not wanted.keys() & {d for _, p in fields.values() for d in p}:
        if any(word in unknown for word in words):
            return None
    return {
        "exact": exact and not conflicts and not unknown,
        "evidence": [label for key, label in FIELDS.items() if key in evidence],
        "conflicts": conflicts,
        "unknown": unknown,
    }


def search_components(query, components, source=None):
    matched = []
    for component in components:
        match = component_match(query, component, source) if query.strip() or source else {
            "exact": False, "evidence": [], "conflicts": [], "unknown": [],
        }
        if match is not None:
            matched.append({**component, "match": match})
    matched.sort(key=lambda part: (
        not part["match"]["exact"], bool(part["match"]["conflicts"]),
        len(part["match"]["unknown"]), -len(part["match"]["evidence"]), part["id"],
    ))
    return matched

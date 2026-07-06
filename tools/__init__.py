from tools.filter_rules import (
    DECLARATIONS as _fr_decls,
    load_filter_rules,
    adjust_filter_rules,
)
from tools.buildings import (
    DECLARATIONS as _b_decls,
    search_buildings,
)
from tools.pipeline import (
    DECLARATIONS as _p_decls,
    collect_and_filter,
)
from tools.web import (
    DECLARATIONS as _w_decls,
    search_web,
    expand_search_area,
    get_rejection_log,
)

TOOL_DECLARATIONS = [*_fr_decls, *_b_decls, *_p_decls, *_w_decls]

TOOL_REGISTRY: dict = {
    "load_filter_rules":  load_filter_rules,
    "adjust_filter_rules": adjust_filter_rules,
    "search_buildings":   search_buildings,
    "collect_and_filter": collect_and_filter,
    "search_web":         search_web,
    "expand_search_area": expand_search_area,
    "get_rejection_log":  get_rejection_log,
}

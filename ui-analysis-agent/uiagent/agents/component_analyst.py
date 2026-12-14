"""Component Analyst agent: explains every captured component of one screen (purpose, behaviour, validations, dependencies,
data meaning, target component) and derives the screen's user-facing features."""
from __future__ import annotations

from pathlib import Path

from uiagent.agents import STR, Agent, arr, enum, obj

FUNCTIONAL_ROLES = ["primary_action", "secondary_action", "destructive_action", "approval_action", "navigation", "menu",
                    "search_criterion", "filter", "data_entry", "selection", "display_only", "data_grid", "list", "pagination",
                    "row_action", "toggle", "file_transfer", "export_print", "help", "session", "layout_frame", "technical", "other"]
FEATURE_TYPES = ["search", "view", "create", "update", "delete", "approve_reject", "export_print", "report", "navigate",
                 "authenticate", "upload_download", "configure", "other"]


def component_schema(cids: list[str], roles: list[str]) -> dict:
    return obj({
        "components": arr(obj({
            "cid": enum(cids),
            "functional_role": enum(FUNCTIONAL_ROLES),
            "description": STR,
            "behaviour": STR,
            "validations": arr(STR),
            "dependencies": STR,
            "data_meaning": STR,
            "target_component": STR,
        })),
        "features": arr(obj({
            "name": STR,
            "type": enum(FEATURE_TYPES),
            "description": STR,
            "components": arr(enum(cids)),
            "roles": arr(enum(roles)),
            "preconditions": STR,
            "business_rules": arr(STR),
        })),
        "interaction_notes": STR,
    })


class ComponentAnalyst(Agent):
    name = "Component Analyst"
    role_text = ("You reverse-engineer the components of one screen for a modernisation specification. For EVERY component id in "
                 "the inventory return one entry: its functional role, what it is for in business terms, its behaviour (what "
                 "happens when the user interacts, from the events, form and script evidence), its validations (from attributes "
                 "such as required, maxlength, pattern, readonly, from script messages and checks; quote messages exactly), "
                 "dependencies on other components (cascading lists, enable/disable, fields copied or recalculated; name them by "
                 "id), the business data it shows or captures (entity and attribute, e.g. 'Customer.creditLimit'), and the "
                 "equivalent component in the target design system. Then list the features the screen offers to users: each "
                 "feature is a user goal (for example 'Search customers by ID', 'Approve a credit limit change') with the "
                 "components that implement it, the roles that have it (from the per-role availability), its preconditions "
                 "and the business rules that apply. Use only the evidence; write 'unknown' instead of guessing. The ids (c1, c2, "
                 "...) are only for the 'cid' and 'components' fields: in all free text, name other components by their label.")

    def analyse(self, screen: dict, inventory_text: str, cids: list[str], roles: list[str], screenshot: Path | None) -> dict:
        target = self.cfg.get("design", {}).get("target_design_system", "Fluent UI React v9")
        user = (f"Target design system: {target}\nScreen: {screen['name']} ({screen.get('type') or 'unknown type'}) at {screen['url']}\n"
                f"Purpose: {screen.get('purpose') or 'unknown'}\nRoles that reached it: {', '.join(roles)}\n\n"
                f"COMPONENT INVENTORY (measured in the live page)\n{inventory_text}")
        images = [screenshot] if screenshot and screenshot.exists() and self.cfg["ai"].get("vision", True) else None
        return self.ask(user, "component_analysis", component_schema(cids or ["none"], roles or ["none"]), images=images,
                        max_tokens=int(self.cfg.get("components", {}).get("max_output_tokens", 12000)))

def simplify_components(components):
    return {
        cid: {
            "id": cid,
            "key": comp["key"],
            "name": comp["name"],
            **({"componentSetId": comp["componentSetId"]} if comp.get("componentSetId") else {}),
        }
        for cid, comp in components.items()
    }


def simplify_component_sets(component_sets):
    return {
        sid: {
            "id": sid,
            "key": s["key"],
            "name": s["name"],
            **({"description": s["description"]} if s.get("description") else {}),
        }
        for sid, s in component_sets.items()
    }

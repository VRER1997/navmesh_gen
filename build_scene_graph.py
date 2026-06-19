#!/usr/bin/env python3
"""Build a GT-driven HOV-SG-style scene graph for Habitat scene 102344193.

Usage:
    conda run -n habitat python build_scene_graph.py
Outputs (in room_102344193/output/):
    scene_graph.json, scene_graph_viewer.html
View:
    python -m http.server 8000   # from repo root, then open
    http://localhost:8000/room_102344193/output/scene_graph_viewer.html
"""
import json
import os
import shutil

import scene_graph_lib as sg


def main():
    lexicon = sg.load_lexicon(sg.LEXICON_PATH)
    sem_ids = sg.load_semantic_ids(sg.OBJECTS_DIR)
    objs = sg.load_objects(sg.SCENE_JSON, sem_ids, lexicon)

    mapping = sg.load_recovery_mapping()
    recovered = sg.recover_categories(objs, mapping)

    sg.assign_rooms(objs, sg.ROOMS)

    for o in objs:
        o["aabb"] = sg.compute_object_aabb(o, sg.OBJECTS_DIR)
        o["render_asset"] = sg.resolve_render_asset(
            o["template"], sg.OBJECTS_DIR, sg.OUTPUT_DIR)

    graph = sg.build_graph(objs, sg.ROOMS)
    graph["stats"]["recovered_categories"] = recovered

    os.makedirs(sg.OUTPUT_DIR, exist_ok=True)
    out_json = os.path.join(sg.OUTPUT_DIR, "scene_graph.json")
    with open(out_json, "w") as f:
        json.dump(graph, f, indent=2)

    viewer_src = os.path.join(sg.BASE, "viewer_template.html")
    viewer_dst = os.path.join(sg.OUTPUT_DIR, "scene_graph_viewer.html")
    shutil.copyfile(viewer_src, viewer_dst)

    s = graph["stats"]
    print("=== scene graph built ===")
    print(f"  objects:        {s['num_objects']}")
    print(f"  rooms:          {s['num_rooms']}")
    print(f"  recovered cats: {s['recovered_categories']}")
    print(f"  unknown cats:   {s['unknown_categories']}")
    print(f"  unassigned:     {s['unassigned_objects']}")
    print(f"  aabb success:   {s['aabb_success']}/{s['num_objects']}")
    for r in graph["nodes"]["rooms"]:
        print(f"    {r['id']:11s} {r['type']:13s} {len(r['object_ids'])} objects")
    print(f"  wrote {out_json}")
    print(f"  wrote {viewer_dst}")


if __name__ == "__main__":
    main()

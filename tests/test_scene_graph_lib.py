import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scene_graph_lib as sg

TESTS = []
def test(fn): TESTS.append(fn); return fn


@test
def test_load_objects_count_and_fields():
    lexicon = sg.load_lexicon(sg.LEXICON_PATH)
    sem_ids = sg.load_semantic_ids(sg.OBJECTS_DIR)
    objs = sg.load_objects(sg.SCENE_JSON, sem_ids, lexicon)
    assert len(objs) == 95, len(objs)
    o = objs[0]
    assert set(o) >= {"id", "template", "category", "semantic_id",
                      "translation", "rotation", "scale"}, set(o)
    assert o["id"] == "obj_0"
    assert len(o["translation"]) == 3 and len(o["rotation"]) == 4
    # 72 of 95 resolve to a real category before recovery.
    named = [x for x in objs if x["category"] != "unknown"]
    assert len(named) == 72, len(named)


def main():
    for fn in TESTS:
        fn(); print("PASS", fn.__name__)
    print("ALL PASS")

if __name__ == "__main__":
    main()

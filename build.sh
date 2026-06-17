python build_habitat_navmesh_best.py \
  --dataset room_102344193/hssd-hab/hssd-hab.scene_dataset_config.json \
  --scene room_102344193/hssd-hab/scenes/102344193.scene_instance.json \
  --out room_102344193/output/102344193.best.navmesh \
  --include-static-objects \
  --agent-height 1.2 \
  --agent-radius 0.18 \
  --cell-size 0.03 \
  --cell-height 0.03 \
  --preview
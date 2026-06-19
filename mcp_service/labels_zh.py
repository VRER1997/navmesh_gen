"""English -> Chinese labels for room types and object categories.

Mirrors the viewer's map so chat answers can localize names. Unmapped terms
fall back to the English string via `zh()`.
"""
LABELS_ZH = {
    # room types
    "bathroom": "卫生间", "bedroom": "卧室", "game_room": "游戏室",
    "kitchen": "厨房", "living_room": "客厅", "nursery": "育婴室",
    "unassigned": "未分配区域",
    # object categories
    "animal": "动物", "arcade_game": "街机", "art_frame": "画框",
    "baby_changing_station": "婴儿护理台", "bag": "包", "balcony": "阳台",
    "bar": "吧台", "basin": "洗手盆", "basket": "篮子", "bathrobe": "浴袍",
    "bed": "床", "cabinet": "柜子", "candle": "蜡烛", "carpet": "地毯",
    "computer": "电脑", "couch": "沙发", "decorative_&_living_accessories": "装饰摆件",
    "dishwasher": "洗碗机", "door": "门", "hanger": "衣架",
    "hanging_clothes": "挂衣", "kitchen_appliance": "厨房电器",
    "kitchen_utensil": "厨具", "lamp": "灯", "laundry_basket": "洗衣篮",
    "machine": "机器", "mantel_clock": "座钟", "mirror": "镜子",
    "picture": "图画", "picture_frame": "相框", "plant": "植物", "seat": "座椅",
    "shelf": "架子", "shower": "淋浴", "stool": "凳子", "surfboard": "冲浪板",
    "table": "桌子", "toilet": "马桶", "towel_rack": "毛巾架", "tray": "托盘",
    "tv": "电视", "wardrobe": "衣柜", "washer_dryer": "洗烘一体机", "window": "窗户",
}


def zh(name):
    return LABELS_ZH.get(name, name)

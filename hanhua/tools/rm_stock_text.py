"""Conservative local defaults for RPG Maker MV/MZ. Never replace arbitrary matching dialogue."""
from __future__ import annotations

import local_qwen


# Require both the exact Japanese source and the database field. If a game has
# repurposed a stock key, the writer's words take precedence over its old name.
_SYSTEM = {
    "alwaysDash": ("常時ダッシュ", "默认奔跑"),
    "commandRemember": ("コマンド記憶", "记住上次指令"),
    "touchUI": ("タッチUI", "触控按钮"),
    "possession": ("持っている数", "持有数量"),
    "saveMessage": ("どのファイルにセーブしますか？", "要保存到哪个存档位？"),
    "loadMessage": ("どのファイルをロードしますか？", "要读取哪个存档？"),
    "file": ("ファイル", "存档"),
    "autosave": ("オートセーブ", "自动存档"),
    "expTotal": ("現在の%1", "当前%1"),
    "expNext": ("次の%1まで", "距离下一级%1"),
    "partyName": ("%1たち", "%1一行人"),
    "emerge": ("%1が出現！", "%1出现了！"),
    "preemptive": ("%1は先手を取った！", "%1抢占了先机！"),
    "surprise": ("%1は不意をつかれた！", "%1遭到了偷袭！"),
    "escapeStart": ("%1は逃げ出した！", "%1逃跑了！"),
    "escapeFailure": ("しかし逃げることはできなかった！", "没能逃脱！"),
    "victory": ("%1の勝利！", "%1获胜了！"),
    "defeat": ("%1は戦いに敗れた。", "%1战败了。"),
    "obtainExp": ("%1 の%2を獲得！", "获得了%1点%2！"),
    "obtainGold": (r"お金を %1\G 手に入れた！", r"获得了%1\G！"),
    "obtainItem": ("%1を手に入れた！", "获得了%1！"),
    "levelUp": ("%1は%2 %3 に上がった！", "%1升到了%2 %3！"),
    "obtainSkill": ("%1を覚えた！", "学会了%1！"),
    "criticalToActor": ("痛恨の一撃！！", "痛恨一击！！"),
    "criticalToEnemy": ("会心の一撃！！", "会心一击！！"),
    "useItem": ("%1は%2を使った！", "%1使用了%2！"),
    "actorDamage": ("%1は %2 のダメージを受けた！", "%1受到了%2点伤害！"),
    "actorDrain": ("%1は%2を %3 奪われた！", "%1被吸走了%3点%2！"),
    "actorNoDamage": ("%1はダメージを受けていない！", "%1没有受到伤害！"),
    "actorNoHit": ("ミス！　%1はダメージを受けていない！", "未命中！%1没有受到伤害！"),
    "enemyDamage": ("%1に %2 のダメージを与えた！", "对%1造成了%2点伤害！"),
    "enemyDrain": ("%1の%2を %3 奪った！", "从%1身上吸取了%3点%2！"),
    "enemyNoDamage": ("%1にダメージを与えられない！", "未能对%1造成伤害！"),
    "enemyNoHit": ("ミス！　%1にダメージを与えられない！", "未命中！未能对%1造成伤害！"),
    "evasion": ("%1は攻撃をかわした！", "%1躲过了攻击！"),
    "magicEvasion": ("%1は魔法を打ち消した！", "%1抵消了魔法！"),
    "magicReflection": ("%1は魔法を跳ね返した！", "%1反弹了魔法！"),
    "counterAttack": ("%1の反撃！", "%1发起了反击！"),
    "substitute": ("%1が%2をかばった！", "%1保护了%2！"),
    "buffAdd": ("%1の%2が上がった！", "%1的%2提升了！"),
    "debuffAdd": ("%1の%2が下がった！", "%1的%2降低了！"),
    "buffRemove": ("%1の%2が元に戻った！", "%1的%2恢复了原状！"),
    "actionFailure": ("%1には効かなかった！", "对%1没有效果！"),
}
for _side in ("actor", "enemy"):
    _SYSTEM[_side + "Recovery"] = ("%1の%2が %3 回復した！", "%1的%2恢复了%3！")
    _SYSTEM[_side + "Gain"] = ("%1の%2が %3 増えた！", "%1的%2增加了%3！")
    _SYSTEM[_side + "Loss"] = ("%1の%2が %3 減った！", "%1的%2减少了%3！")

# RPG Maker reads these labels by array position. A matching title in dialogue,
# an item name, or a repurposed command is not evidence of the same meaning.
_TERMS = {
    ("basic", 0): ("レベル", "等级"),
    ("basic", 8): ("経験値", "经验值"),
    ("commands", 0): ("戦う", "战斗"),
    ("commands", 1): ("逃げる", "逃跑"),
    ("commands", 2): ("攻撃", "攻击"),
    ("commands", 4): ("アイテム", "道具"),
    ("commands", 5): ("スキル", "技能"),
    ("commands", 6): ("装備", "装备"),
    ("commands", 7): ("ステータス", "状态"),
    ("commands", 8): ("並び替え", "调整队列"),
    ("commands", 9): ("セーブ", "存档"),
    ("commands", 10): ("ゲーム終了", "结束游戏"),
    ("commands", 11): ("オプション", "选项"),
    ("commands", 14): ("大事なもの", "重要物品"),
    ("commands", 15): ("装備", "装备"),
    ("commands", 16): ("最強装備", "最强装备"),
    ("commands", 17): ("全て外す", "全部卸下"),
    ("commands", 18): ("ニューゲーム", "新游戏"),
    ("commands", 19): ("コンティニュー", "继续游戏"),
    ("commands", 21): ("タイトルへ", "返回标题画面"),
    ("commands", 22): ("やめる", "取消"),
    ("commands", 24): ("購入する", "购买"),
    ("commands", 25): ("売却する", "出售"),
    ("params", 0): ("最大ＨＰ", "最大HP"),
    ("params", 1): ("最大ＭＰ", "最大MP"),
    ("params", 2): ("攻撃力", "攻击力"),
    ("params", 7): ("運", "幸运"),
}
_SKILLS = {
    "%1の攻撃！": "%1发起了攻击！",
    "%1は身を守っている。": "%1正在防御。",
    "%1は逃げてしまった。": "%1逃走了。",
    "%1は様子を見ている。": "%1正在观望。",
    "%1は%2を放った！": "%1施放了%2！",
    "%1は%2を使った！": "%1使用了%2！",
    "%1は%2を唱えた！": "%1咏唱了%2！",
    "%1は%2を行った！": "%1使出了%2！",
    "%1は%2を始めた！": "%1开始了%2！",
    "%1は応援した！": "%1为同伴加油！",
    "%1の吸血攻撃！": "%1发动了吸血攻击！",
    "%1の連続攻撃！": "%1发动了连续攻击！",
    "%1は体当たりをした！": "%1使出了冲撞！",
    "%1は粘液を吹きかけた！": "%1喷出了黏液！",
    "%1は瞑想した！": "%1开始冥想！",
    "%1は、闘志をみなぎらせた！": "%1斗志昂扬！",
    "%1は奇妙なダンスを踊った！": "%1跳起了奇怪的舞蹈！",
    "%1は子守唄を歌った！": "%1唱起了摇篮曲！",
    "%1は誘惑の歌を歌った！": "%1唱起了诱惑之歌！",
    "%1は沈黙の歌を歌った！": "%1唱起了沉默之歌！",
    "%1は地震をおこした！": "%1引发了地震！",
    "%1は津波をおこした！": "%1引发了海啸！",
    "%1は薙ぎ払った！": "%1使出了横扫！",
    "%1は祈りを捧げた！": "%1献上了祈祷！",
    "%1は仲間をかばっている。": "%1正在保护同伴。",
    "%1は一喝した！": "%1大喝一声！",
    "%1は心を無にした！": "%1摒除了杂念！",
    "%1は隙をうかがっている。": "%1正在寻找破绽。",
    "%1は隠れた。": "%1躲了起来。",
}
_STATE_START = {
    "%1は倒れた！": "%1倒下了！",
    "%1は毒にかかった！": "%1中毒了！",
    "%1は暗闇に閉ざされた！": "%1陷入了黑暗！",
    "%1は沈黙した！": "%1被沉默了！",
    "%1は激昂した！": "%1被激怒了！",
    "%1は混乱した！": "%1陷入了混乱！",
    "%1は魅了された！": "%1被魅惑了！",
    "%1は眠った！": "%1睡着了！",
    "%1はしびれて動けなくなった！": "%1麻痹了，无法行动！",
    "%1はバランスを崩した！": "%1失去了平衡！",
    "%1は狙われやすくなった！": "%1更容易成为目标了！",
    "%1は狙われにくくなった！": "%1不容易成为目标了！",
    "%1は炎の力を身にまとった。": "%1身上缠绕着火焰之力。",
    "%1は氷の力を身にまとった。": "%1身上缠绕着冰霜之力。",
    "%1は雷の力を身にまとった。": "%1身上缠绕着雷电之力。",
}
_STATE_ENEMY = {
    "%1を倒した！": "击倒了%1！",
    "%1に毒をかけた！": "%1中毒了！",
    "%1を暗闇に閉ざした！": "%1陷入了黑暗！",
    "%1を沈黙させた！": "%1被沉默了！",
    "%1を激昂させた！": "%1被激怒了！",
    "%1を混乱させた！": "%1陷入了混乱！",
    "%1を魅了した！": "%1被魅惑了！",
    "%1を眠らせた！": "%1睡着了！",
    "%1を麻痺させた！": "%1麻痹了！",
}
_STATE_ACTIVE = {
    "%1は眠っている。": "%1还在沉睡。",
    "%1は体がしびれて動けない！": "%1身体麻痹，无法行动！",
    "%1はバランスを崩している……": "%1站立不稳……",
}
_STATE_END = {
    "%1は立ち上がった！": "%1站了起来！",
    "%1の毒が消えた！": "%1解毒了！",
    "%1の暗闇が消えた！": "%1恢复了视力！",
    "%1の沈黙が解けた！": "%1解除了沉默！",
    "%1は我に返った！": "%1恢复了理智！",
    "%1は目を覚ました！": "%1醒来了！",
    "%1の麻痺が解けた！": "%1解除了麻痹！",
    "%1は体勢を立て直した！": "%1重新站稳了！",
}
_DATABASE = {
    ("Skills.json", "message1"): _SKILLS,
    ("States.json", "message1"): _STATE_START,
    ("States.json", "message2"): _STATE_ENEMY,
    ("States.json", "message3"): _STATE_ACTIVE,
    ("States.json", "message4"): _STATE_END,
}
_YES_NO = {"はい": "是", "いいえ": "否"}


def _catalog():
    # A name by itself can be a character, a location or an unrelated ability.
    # Keep the exact effect alongside it. Database IDs vary between games.
    for name, label, state, effect in (
        ("ポイズン", "施毒", "毒", "中毒"),
        ("ブラインド", "致盲", "暗闇", "失明"),
        ("コンフューズ", "混乱", "混乱", "陷入混乱"),
        ("スリープ", "催眠", "睡眠", "陷入睡眠"),
        ("パラライズ", "麻痹", "麻痺", "陷入麻痹"),
    ):
        yield "Skills", name, label, f"敵全体を{state}状態にする。", f"使全体敌人{effect}。"
    yield "Skills", "サイレンス", "沉默", "敵全体の魔法を封印する。", "封印全体敌人的魔法。"
    for name, label, stat, attr in (
        ("ウェポン", "武器", "攻撃力", "攻击力"), ("アーマー", "护甲", "防御力", "防御力"),
        ("スピリット", "精神", "魔法力", "魔法力"), ("ディバイン", "神圣", "魔法防御力", "魔法防御力"),
    ):
        yield ("Skills", name+"ブレス", label+"祝福", f"味方単体の{stat}を上げる。\n２回まで重ねがけできる。",
               f"提高一名队友的{attr}。\n最多可叠加2次。")
        yield ("Skills", name+"カース", label+"诅咒", f"敵全体の{stat}を下げる。\n２回まで重ねがけできる。",
               f"降低全体敌人的{attr}。\n最多可叠加2次。")
    for single, single_zh, group, group_zh, element, attr in (
        ("ファイア", "火球", "フレイム", "烈焰", "炎", "火"),
        ("アイス", "冰锥", "ブリザード", "暴风雪", "氷", "冰"),
        ("サンダー", "落雷", "スパーク", "雷光", "雷", "雷"),
        ("ウォーター", "水球", "ウェーブ", "巨浪", "水", "水"),
        ("ストーン", "岩石", "クェイク", "地裂", "土", "土"),
        ("ウインド", "风刃", "トルネード", "龙卷风", "風", "风"),
        ("セイント", "圣光", "スターライト", "星光", "光", "光"),
        ("シェイド", "暗影", "ダークネス", "黑暗", "闇", "暗"),
    ):
        for rank in "ⅠⅡⅢ":
            yield ("Skills", single+rank, single_zh+rank, f"敵単体に{element}属性のダメージを与える。",
                   f"对单个敌人造成{attr}属性伤害。")
            yield ("Skills", group+rank, group_zh+rank, f"敵全体に{element}属性のダメージを与える。",
                   f"对全体敌人造成{attr}属性伤害。")
    for rank in "ⅠⅡⅢ":
        yield "Skills", "ヒール"+rank, "治疗"+rank, "味方単体のＨＰを回復する。", "恢复一名队友的HP。"
        yield "Skills", "リカバー"+rank, "群体治疗"+rank, "味方全体のＨＰを回復する。", "恢复全体队友的HP。"
        yield "Skills", "バースト"+rank, "爆裂"+rank, "敵単体に防御無視のダメージを与える。", "无视防御，对单个敌人造成伤害。"
        yield "Skills", "ニュークリア"+rank, "核击"+rank, "敵全体に防御無視のダメージを与える。", "无视防御，对全体敌人造成伤害。"
    for name, label, effect, meaning in (
        ("キュアーⅠ", "净化Ⅰ", "味方単体の毒・麻痺・睡眠を治療する。", "解除一名队友的中毒、麻痹和睡眠状态。"),
        ("キュアーⅡ", "净化Ⅱ", "味方単体の戦闘不能以外の状態異常を治療する。", "解除一名队友除无法战斗外的异常状态。"),
        ("キュアーⅢ", "净化Ⅲ", "味方全体の戦闘不能以外の状態異常を治療する。", "解除全体队友除无法战斗外的异常状态。"),
        ("レイズⅠ", "复活Ⅰ", "味方単体を戦闘不能から復活させる。", "使一名无法战斗的队友复活。"),
        ("レイズⅡ", "复活Ⅱ", "味方単体を戦闘不能から復活させ、ＨＰを大きく回復する。", "使一名无法战斗的队友复活并恢复大量HP。"),
        ("スピンクラッシュ", "旋风重击", "敵全体に対して強攻撃を行う。", "对全体敌人发动强力攻击。"),
        ("ライフドレイン", "生命吸取", "敵単体のＨＰを吸収する。", "吸取单个敌人的HP。"),
        ("マナドレイン", "魔力吸取", "敵単体のＭＰを吸収する。", "吸取单个敌人的MP。"),
    ):
        yield "Skills", name, label, effect, meaning
    for name, label, effect, meaning in (
        ("ライフアップ", "HP上限提升", "最大ＨＰを５０ポイント上げる。", "提高50点HP上限。"),
        ("マナアップ", "MP上限提升", "最大ＭＰを１０ポイント上げる。", "提高10点MP上限。"),
        ("ミラクルドロップ", "奇迹之滴", "ＨＰとＭＰを半分回復する。", "恢复一半HP和MP。"),
        ("エンカウントダウナー", "遇敌率降低", "しばらくの間、敵との遭遇率を半減させる。", "在一段时间内使遇敌率减半。"),
        ("ディスペルハーブ", "净化草", "戦闘不能以外の状態異常を回復する。", "可解除异常状态，无法战斗除外。"),
        ("スティミュラント", "复苏剂", "戦闘不能から復活させる。（ＨＰ半分回復）", "复活并恢复一半HP。"),
    ):
        yield "Items", name, label, effect, meaning
    for name, label, stat, attr in (
        ("パワー", "力量", "攻撃力", "攻击力"), ("ガード", "防御", "防御力", "防御力"),
        ("マジック", "魔力", "魔法力", "魔法力"), ("レジスト", "魔防", "魔法防御力", "魔法防御力"),
        ("スピード", "敏捷", "敏捷性", "敏捷"), ("ラック", "幸运", "運", "幸运"),
    ):
        yield "Items", name+"アップ", label+"提升", f"{stat}を３ポイント上げる。", f"提高3点{attr}。"
    yield ("Items", "ドロップアッパー", "掉落率提升", "しばらくの間\n戦闘で得られるアイテムや賞金の獲得率を上げる。",
           "在一段时间内提高战斗后\n获得道具和奖金的概率。")
    yield "Weapons", "ショートソード", "短剑", "【剣】軽くて扱いやすい刀身の短い剣。", "【剑】轻巧顺手的短剑。"
    yield "Weapons", "ロングソード", "长剑", "【剣】鋭い切れ味を誇る戦闘用の長剣。", "【剑】剑刃锋利的战斗长剑。"
    yield "Weapons", "ファルシオン", "弯刃剑", "【剣】反りのある刀身をもつ幅広の剣。", "【剑】剑身宽阔、剑刃弯曲的剑。"
    yield "Armors", "マスターサークレット", "贤者之冠", "【魔法装備】守護の魔法がかけられた賢者の冠。", "【魔法装备】施加了守护魔法的贤者之冠。"
    yield "Armors", "ガッツリング", "斗志戒指", "【装飾品】ＴＰのチャージ率が上がる指輪。", "【饰品】提高TP积攒速度的戒指。"
    yield ("Armors", "ポイズンガード", "抗毒戒指", "【装飾品】毒・麻痺に、かかりにくくなる指輪。",
           "【饰品】降低中毒或麻痹概率的戒指。")
    yield ("Armors", "ポイズンガードＳ", "抗毒戒指S", "【装飾品】毒・麻痺を完全に防ぐ指輪。",
           "【饰品】可免疫中毒和麻痹的戒指。")
    yield ("Armors", "メンタルガード", "精神防护戒指", "【装飾品】睡眠・沈黙・混乱・魅了・激昂に\nかかりにくくなる指輪。",
           "【饰品】佩戴这枚戒指可降低陷入睡眠、\n沉默、混乱、魅惑或激昂状态的概率。")
    yield ("Armors", "メンタルガードＳ", "精神防护戒指S", "【装飾品】睡眠・沈黙・混乱・魅了・激昂を\n完全に防ぐ指輪。",
           "【饰品】佩戴这枚戒指可免疫睡眠、\n沉默、混乱、魅惑和激昂。")


_NAMES = {}
for _file, _name, _label, _effect, _meaning in _catalog():
    _filename = _file + ".json"
    _NAMES[_filename, _name] = (_effect, _label)
    _DATABASE.setdefault((_filename, "description"), {})[_effect] = _meaning


def all_pairs():
    yield from _SYSTEM.values()
    yield from _TERMS.values()
    for table in (*_DATABASE.values(), _YES_NO):
        yield from table.items()
    for (_, name), (_, label) in _NAMES.items():
        yield name, label


def _match(text, row, effects):
    if text in _YES_NO and row.get("kind") == "choice":
        choices = row.get("after")
        if choices in (["はい", "いいえ"], ["いいえ", "はい"]) and row.get("choice") == choices.index(text):
            return _YES_NO.get(text)
    if row.get("file") == "System.json":
        if row.get("kind") == "termMessage":
            pair = _SYSTEM.get(row.get("key"))
        elif row.get("kind") == "terms":
            pair = _TERMS.get((row.get("group"), row.get("index")))
        else:
            return None
        return pair[1] if pair and pair[0] == text else None
    if row.get("kind") == "db":
        field = row.get("file"), row.get("field")
        if field[1] == "name" and type(row.get("id")) is int:
            named = _NAMES.get((field[0], text))
            if named and effects.get((field[0], row["id"])) == named[0]:
                return named[1]
        return _DATABASE.get(field, {}).get(text)
    return None


def suggestions(locations, terms):
    effects = {}
    for text, rows in locations.items():
        for row in rows or ():
            if row.get("kind") == "db" and row.get("field") == "description" and type(row.get("id")) is int:
                key = row.get("file"), row["id"]
                effects[key] = text if key not in effects else None
    result = {}
    for text, rows in locations.items():
        if not rows or not (value := _match(text, rows[0], effects)) or any(local_qwen.matched_terms(text, terms)):
            continue
        if all(_match(text, row, effects) == value for row in rows[1:]) and local_qwen.same_game_controls(text, value):
            result[text] = value
    return result

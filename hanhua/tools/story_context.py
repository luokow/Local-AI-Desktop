"""Source-based cues for RPG Maker scenes. All observations belong to one work."""
from collections import Counter, defaultdict
import re
import unicodedata

import story_contrast


KINDS = frozenset(("message","choice","scroll"))
NEGATIVE = "剧情否定待核"
DIRECTION = "剧情方向待核"
PERSON = "指代待核"
DRIFT = "内容偏离待核"
INCONSISTENT = "同句指代不一致"
ICON = "图形标记不符"
NUMBER = "数字来源待核"
ADDRESS = "称呼待核"
ACTION = "操作不符"
FORM = "称呼不一致"
DECISION = "选择意思相反"
_NEG = re.compile(r"(?:ないで(?:ください|くれ|下さい)?|ません(?:でした)?|なかった|できぬ|べからず|いけない|禁止|できない|ならない|てはだめ|てはダメ|(?<![くがはも])ない)(?:よ|ぞ|ね|わ|んだ|のだ|から|こと|です|だ|で|な|し|の|ぜ|よね)?[ \t。、！!…」』]*$")
_EXEMPT = re.compile(r"なければ|なくては|ないと(?:いけ|なら|だめ|ダメ)|なくちゃ|なきゃ|ないわけ|ないことはない|ないで(?:も|いい)|しかない|ほかない|に違いない|ざるを得|ずにはいられ|かもしれない|じゃない[かの？?]|ではない[かの？?]|ありませんか|ませんか|しょうがない|仕方ない|構わない|さもないと|かまわない|たまらない|つまらない|危ない|少ない|切ない|幼い|もったいない|汚い|きたない|くだらない|間違いない|足りない|すまない|おかしい|しかありません")
_ZNEG = re.compile(r"不|没|无|未|勿|别|难以|禁止|拒绝|休想|谢绝|严禁|免得|取消|欠缺|缺乏|失败|阻止|切忌|莫|再也|毫无|空空|无法|避免|杜绝|什么也|停止|休得|劝阻|封锁|从未|休要|阻拦|省得|除非")
_OTHER = re.compile(r"[?？]|か[。！!]*$|ない[かよ]ね")
_HONOR = re.compile(r"([ァ-ヺー]{2,14}|[一-鿿]{1,6})(ちゃん|さま|さん|せんせい|殿下|姫様|先輩|師匠|先生|くん|様|君|殿)")
_KIN = re.compile(r"(?:(?:お|大)?(?:兄|姉|父|母|爺|婆)(?:さん|ちゃん|様|さま)|兄貴|姉貴|お兄|お姉|妹よ|弟よ|師匠|先輩|先生|隊長|陛下|殿下)")
_SELF = re.compile(r"(?:わたくし|あたし|わたし|俺様|ぼく|僕|俺|私|わし|拙者)(?=[はがのもにをだ、])")
_ENDINGS = (("礼貌语",r"(?:です|ます|ません|でした|ください|ございます)(?:よ|ね|か)?[。!?！？…]*$"),
            ("随意语气",r"(?:だぜ|だぞ|だよ|だね|じゃん|くれ|だろ|だよね|なんだ)[。!?！？…]*$"),
            ("敬语",r"おります|いたします|存じます|くださいます|でございます"))
_ERRORS = {
    NEGATIVE:"核对能否、禁止、拒绝或否定是否被翻成了肯定。",
    DIRECTION:"原文和译文的方向、先后或动作可能相反。",
    PERSON:"核对这一句指的是谁，注意主语和受事。",
    DRIFT:"短句译文新增了多类时间、地点或活动信息，请对照原文和上下文。",
    INCONSISTENT:"同一原文另有整段译法。结合实际场景确认指代，不推断词典条目之间的先后。",
    ICON:"图形标记的数量、内容或顺序与原文不同，须对照原句和实际显示。",
    NUMBER:"该片段可能前接动态数值，请对照完整句，避免给无数字的片段补上固定数字。",
    ADDRESS:"请核对辈分和称呼，不要把人物称呼当作亲属关系的证明。",
    FORM:"同一说话人对同一人的称呼有不同译法，结合场景判断。",
    DECISION:"请对照原文，检查接受与拒绝、继续与停止等相反动作。",
}
# A bounded set of explicit action verbs. Inflected negatives are a separate question.
_DECISIONS=(
    (r"受け入れる|引き受ける|承諾する|受諾する|受ける|同意する|応じる",r"断る|拒否する|拒む|辞退する|遠慮する",
     ("接受","同意","答应","接下","接取","承接"),("拒绝","谢绝","婉拒","推辞")),
    (r"続ける|続行する|継続する|再開する",r"やめる|止める|中止する|停止する|取りやめる|辞める",
     ("继续","恢复","接着"),("停止","中止","终止","放弃","结束")),
    (r"開ける|開く",r"閉じる|閉める",("开启","打开"),("关闭","关上")),
    (r"買う|購入する",r"売る|売却する",("买入","购买","买下","买"),("出售","卖出","卖掉","卖")),
    (r"増やす|上げる",r"減らす|下げる",("增加","提升","提高","上调"),("减少","降低","下降","下调")),
    (r"入る|入場する",r"出る|退出する|退場する",("进入","进去","入场"),("离开","出去","退出","退场")),
    (r"賛成する|賛成",r"反対する|反対",("赞成","支持","同意"),("反对","不同意")),
    (r"許可する|許す",r"禁止する|禁じる",("允许","许可","准许"),("禁止","不允许","不许")),
)
_VERBS=tuple((re.compile(r"(?:^|[をにはが])(?:"+pattern+r")[。！!]*$"),right,wrong)
    for a,b,p,q in _DECISIONS for pattern,right,wrong in ((a,p,q),(b,q,p)))


def opposite(source,old):
    if (len(source)>26 or len(old)>30 or re.search("ない|なかっ|なけれ|ずに|ません|では|せず|たら|けれど|てから|[、，？?「『]",source)
            or re.search("不曾|无法|没有|别|无须|不要|拒绝接受|未能|[、，？?]",old)):
        return ()
    for pat,right,wrong in _VERBS:
        if not pat.search(source):continue
        for word in wrong:
            if not old.startswith(word):continue
            if any(old.startswith(good) and len(good)>len(word) for good in right):return ()
            tail=old[len(word):]
            if any(other in tail for other in (*right,*wrong)):return ()
            return tuple(good+tail for good in right)
    return ()


# Only use contrast pairs as hints. More than one of a pair on either side is ambiguous.
_PAIRS = (
    ("東(?!京|海|北|南|西)","西(?!京|海|北|南|東)","东(?!京|西)","西(?!京|东)"),("北(?!海|京|東|西)","南(?!海|京|東|西)","北(?!京|海)","南(?!京|海)"),
    ("左","右","左","右"),("上り|登る|上がる","下り|降りる|下がる","上楼|上去|往上|上山","下楼|下去|往下|下山"),
    ("開け|開く|開い","閉め|閉じ|閉ま","打开|开门|开启","关闭|关门|关上"),
    ("増や|増え|上昇","減ら|減っ|減少|低下","增加|提高|上升","减少|降低|下降"),
    ("買[いっうえお]","売[りっるれろ]","买","卖"),
    ("昨日","明日","昨天|昨日","明天|明日"),
    ("朝(?:に|の|だ|まで|から|、)","夜(?:に|の|だ|まで|から|、)","早上|清晨|上午","夜里|晚上|深夜"),
    ("入って|入る|入れます","出て|出る|出られます","进去|进入|进来","出去|离开|出来"),
    ("勝った|勝ちました","負けた|負けました","胜利|赢了","输了|战败"),
    ("受け取[るっり]","渡[しすせ]","接过|收到|收下","交给|递给|交出"),
)
_PAIRS=tuple(tuple(re.compile(part) for part in row) for row in _PAIRS)
_ADDRESS_PAIRS=tuple(tuple(re.compile(p) for p in row) for row in (
    ("兄","(?:妹|弟|姉)","哥哥|大哥|兄长|哥[，！。 ]","妹妹|弟弟|姐姐|姊姊"),
    ("姉","(?:兄|弟|妹)","姐姐|姊姊|姐[，！。 ]","哥哥|弟弟|妹妹|兄长"),
    ("父","母","父亲|爸爸|爹","母亲|妈妈|娘亲"),
    ("弟","妹","弟弟","妹妹"),
))
_THIRD=tuple(re.compile(p) for p in (r"彼女(?:たち)?[はがにもをのと]",r"彼(?:ら)?[はがにもをのと]",r"她",r"(?<!其)他"))
_FIRST=tuple(re.compile(p) for p in (r"^(?:俺|僕|私|わたし|ぼく|あたし|わたくし|わし|拙者)(?:たち|達|ら)?[はがも]",
    r"^(?:君|お前|あなた|きみ|貴方|あんた|おまえ)(?:たち|達|ら)?[はがも]",r"^(?:我|咱)",r"^(?:你|您)"))
_QUOTE = re.compile(r"[『「“”』」]")
_CONTROL = re.compile(r"\\(?:[A-Za-z]+(?:\[[^\]]*\])?|.)")
_CALL = re.compile(r"^(?:(?P<title>[ァ-ヺー一-鿿]{1,14})[『「])?(?P<name>[あ-ゖァ-ヺー一-鿿]{1,14})[、，,！!]\s*"
                   r"(?P<self>わたくし|わたし|あたし|僕|ぼく|俺|私|拙者|わし)[はが](?P<body>[^「『！？?！]+)[」』]?$")
_TITLE = re.compile(r"^(?:[^：:，。、 ]{1,16}(?:说|道)?[：:]\s*|[^，。、 ]{1,16}[「『“])")
_WITHOUT = re.compile(r"(?P<first>逃げ|捨て|落とさ|置か|開け|閉め|壊さ|使わ|飲ま|食べ|殺さ|売ら|買わ|盗ま|受け取ら|待た|走ら|曲がら|戻ら|諦め|助け|渡さ)ずに")
_GIVE = re.compile(r"^([ァ-ヺー]{2,12})[はが]([^はがにを、。]{1,12})を([ァ-ヺー]{2,12})に(?:渡し(?:た|ました)|手渡した|あげた|渡す)[。！!]*$")
_PASS = re.compile(r"^([一-鿿·]{1,10})[把将]([一-鿿]{1,10}?)(交给|递给|送给|给)(了?)([一-鿿·]{1,10})[。！!]*$")


def fact(source):
    """Literal syntax for the model. These alone never prove a mistranslation."""
    match=_CALL.fullmatch(source)
    if match and (_KIN.fullmatch(match["name"]) or _HONOR.fullmatch(match["name"])):
        return f"「{match['name']}」是呼语，后面明确主语「{match['self']}」指说话者本人，不能把听者当主语。"
    match=_GIVE.fullmatch(source)
    if match:
        return f"交出者「{match[1]}」，物品「{match[2]}」，接收者「{match[3]}」。"
    match=_WITHOUT.search(source)
    if match and not _EXEMPT.search(source):
        return f"「{match[0]}」前项动作没有执行，另核实后面的动作。"
    return ""


def _reversed(patterns, source, target):
    a,b,c,d=patterns
    x,y=bool(a.search(source)),bool(b.search(source))
    if x==y:
        return False
    p,q=bool(c.search(target)),bool(d.search(target))
    return p!=q and x!=p


_ADDRESS = re.compile(r"君|きみ|貴方|貴女|あなた|あんた|おまえ|お前|そちら|お宅|てめえ|貴様|[?？「『]|"
                      r"(?:さん|君|ちゃん|様|先生|先輩)[、，,！!]|(?:だろう|だろ|よね|ね|よ|か|のか|なさい)[。！!…]*$")
_HABIT = re.compile(r"(?:いつも|たいてい|普段|毎(?:朝|日|晩|週|回|月|年)|しょっちゅう|よく).{0,40}"
                    r"(?:[てで]い(?:る|た)|[てで]る|ものだ|ようだ|らしい|(?:癖|習慣|日課)(?:だ(?:った)?|があ(?:る|った)))[。…]*$")
_UNABLE = re.compile(r"(?:られない|できない|出来ない|[えけせてねべめれ]ない|かねる|わけにはいかない)[。…]*$")
_REQUEST = re.compile(r"させ|[わかがさたなばまらせ]せ(?:た|る|て|られ)|頼[むんみ]|命じ|言われ|言った|"
                      r"お願い|呼[ぶばびん]|くれ|くださ|もら[うっえ]|いただ[きく]|[てで]ほしい|指示")


def added_viewpoint(src,dst):
    """A review lead for unaddressed narration. No speaker is assigned."""
    if len(src)>60 or _ADDRESS.search(src) or _QUOTE.search(dst) or not re.search(r"[你您]",dst):
        return False
    if re.search(r"[?？]|请|麻烦|能否|您看",dst):
        return False
    if _REQUEST.search(src):
        return False
    if (not _SELF.search(src) and re.search(r"^(?:你|您).{0,18}?(?:让|叫|要|催|命令|吩咐|要求|派|逼|帮)我(?!的)",dst)):
        return True
    if _HABIT.search(src) and re.search(r"[你您](?!的|们的)",dst):
        return True
    return bool(_UNABLE.search(src) and "我" in dst and not _SELF.search(src))


def _viewpoint_shift(source, target):
    """Match sentences inside one entry only. Do not infer a new speaker from a line wrap."""
    if _QUOTE.search(source) or _QUOTE.search(target):
        return False
    def sentences(text):
        return [p.strip() for p in re.findall(r"[^。！？!?]+[。！？!?]*",text) if p.strip()]
    left, right = sentences(source), sentences(target)
    if len(left)!=len(right):
        # A translation may legitimately combine, move or split clauses.
        return False
    for s,t in zip(left,right):
        if _reversed(_FIRST,s,t) or _reversed(_THIRD,s,t) or added_viewpoint(s,t):
            return True
    return False


# Only raise a lead when several unrelated concrete details appear together.
# This does not evaluate general semantic equivalence or authorize an edit.
_DETAILS = tuple((re.compile(jp),re.compile(zh)) for jp,zh in (
    (r"今日|明日|昨日|今夜|今朝|今晩|あした|きのう|ゆうべ|昨夜|日後|先週|今週|来週|今度|曜日|先日|翌日|あす|一昨日|明後日",
     r"昨天|昨日|昨晚|今晚|今早|明天|明早|下周|上周|前天|后天|星期[一二三四五六日天]"),
    (r"図書|本屋|書店|駅|空港|港|病院|学校|教室|食堂|公園|店|屋|会社|事務所|スーパー|コンビニ|ホテル|デパート|カフェ|レストラン|映画館|会場",
     r"图书馆|书店|车站|机场|医院|学校|教室|食堂|公园|商店|公司|办公室|超市|便利店|酒店|咖啡馆|电影院"),
    (r"飛行|列車|汽車|電車|車|鉄道|バス|タクシー|自転|地下鉄|乗[っりる]",r"火车|公交车|地铁|自行车|飞机|出租车|搭车"),
    (r"買|売|購|注文|払|会計|ショッピング|頼[むんみ]|値段",r"买了|购买|卖掉|付款|结账|购物|下单"),
    (r"雨|雪|天気|台風|嵐|晴|雷|曇|風が",r"下雨|下雪|暴雨|台风|雷雨|天气|晴天"),
))


def extra_details(src,dst):
    if len(src)>40 or len(dst)>45 or not re.search(r"[ぁ-ゖァ-ヺ]",src):
        return False
    return sum(bool(zh.search(dst) and not jp.search(src)) for jp,zh in _DETAILS)>=2


def flags(source, translated):
    """Fast conservative hints. They never authorize a model or a write."""
    if not translated or source==translated:
        return []
    src,dst=(_CONTROL.sub("",unicodedata.normalize("NFKC",s)).strip() for s in (source,translated))
    if not src or not dst:
        return []
    found=[]
    if ((_NEG.search(src) or _WITHOUT.search(src)) and not _ZNEG.search(dst) and not _OTHER.search(src) and not _EXEMPT.search(src)
            and not _QUOTE.search(src) and not re.search(r"(?:必ず|絶対に)しも",src)):
        found.append(NEGATIVE)
    elif (parts:=story_contrast.cause(src,dst)) and _NEG.search(parts[0]) and not _ZNEG.search(parts[2]):
        if not _EXEMPT.search(parts[0]) and not _OTHER.search(src) and not _QUOTE.search(src):
            found.append(NEGATIVE)
    if any(_reversed(p,src,dst) for p in _PAIRS):
        found.append(DIRECTION)
    if _viewpoint_shift(src,dst):
        found.append(PERSON)
    if extra_details(src,dst):
        found.append(DRIFT)
    if (re.match(r"^(?:日目|人目|人しか|回(?:目|の)|本目|個目|枚目|歳|円|分間|時間|センチ|メートル|キロ|グラム|ポイント)",src)
            and not re.search(r"[\d一二三四五六七八九十百千万]",src) and re.search(r"\d",dst)):
        found.append(NUMBER)
    call=_CALL.fullmatch(src)
    if call and fact(src) and not re.search("我|咱|本人|在下|本[人少王]",_TITLE.sub("",dst)):
        found.append(PERSON)
    if any(_reversed(p,src,dst) for p in _ADDRESS_PAIRS):
        found.append(ADDRESS)
    if opposite(src,dst):
        found.append(DECISION)
    return found


def priority(row):
    return bool(row.get("flags")) and (not row.get("protected") or row.get("protected_alert",False))


def annotate(rows):
    for row in rows:
        if row["kind"] not in KINDS or row["status"]=="kept":
            continue
        issues=flags(row["source"],row["translation"])
        if NEGATIVE in issues and "疑似漏否定" in row["warnings"]:
            issues.remove(NEGATIVE)
        if issues:
            row["warnings"].extend(i for i in issues if i not in row["warnings"])
            row["status"]="needs_review"


def hint(flag):
    return _ERRORS.get(flag,"")


def _location(point):
    return {k:point[k] for k in ("file","owner","index","choice") if k in point}


TURN_LIMIT=210


def _turn(row):
    return {"speaker":row.get("speaker") or "", "source":row["source"][:TURN_LIMIT],
            "translation":row.get("translation","")[:TURN_LIMIT],"id":row.get("id","")}


def _forms(text):
    """Quote what was actually said. A title is not inferred ancestry or gender."""
    seen=set()
    for match in _HONOR.finditer(text):
        form=match[0]
        if form not in seen and not re.search(r"兄|姉|父|母|弟|妹",match[1]):
            yield form,match[1]
            seen.add(form)
    for match in _KIN.finditer(text):
        form=match[0]
        if form not in seen and not any(full.endswith(form) for full in seen):
            yield form,""
            seen.add(form)


def address_pair(source,translation):
    match=re.match(r"^([^、，,！？!？…。\n]{1,18})[、，,！？!？…]",source.strip())
    target=re.match(r"^([一-鿿·]{1,14})[、，,！!？?…]",translation.strip())
    if match and target and (_HONOR.fullmatch(match[1]) or _KIN.fullmatch(match[1])):
        return match[1],target[1]
    return None


def scene_rows(rows):
    """Build immediate, ordered exchanges from command spans, never by source-string order."""
    scenes=[]
    for r in rows:
        p=r.get("location",{})
        if p.get("kind") not in KINDS:
            continue
        scenes.append(dict(r,kind=p["kind"],file=p.get("file",""),speaker=p.get("speaker") or "",
                           previous=[],following=[],place=_location(p),ambiguous=False))
    def order(r):
        p=r["location"]
        return (str(p.get("file","")),str(p.get("owner","")),
                p.get("index") if type(p.get("index"))==int else -1,
                p.get("choice") if type(p.get("choice"))==int else -1)
    scenes.sort(key=order)
    blocks=defaultdict(list)
    for r in scenes:
        p=r["location"]
        file,owner,index,_=order(r)
        if not owner or not file or index<0:
            r["ambiguous"]=True
            continue
        blocks[(file,owner,index)].append(r)
    for key,group in blocks.items():
        file,owner,index=key
        if len(group)>1 and (not all(r["kind"]=="choice" for r in group)
                             or len({order(r)[3] for r in group})!=len(group)):
            for r in group:
                r["ambiguous"]=True
            continue
        head=group[0]
        size=head["location"].get("count")
        if head["kind"]!="message" or type(size)!=int or size<1:
            continue
        adjacent=blocks.get((file,owner,index+1+size),[])
        if not adjacent:
            continue
        if len(adjacent)==1 and adjacent[0]["kind"]=="message":
            nxt=adjacent[0]
            head["following"]=[_turn(nxt)]
            nxt["previous"]=[_turn(head)]
        elif all(r["kind"]=="choice" for r in adjacent):
            for choice in adjacent:
                choice["previous"]=[_turn(head)]
    return scenes


def profiles(scenes, ambiguous=()):
    """Summarise explicit captions and language observations, never infer a hidden character."""
    voices={}
    calls={}
    for row in scenes:
        speaker=row.get("speaker")
        if not speaker or row["kind"]!="message" or row.get("ambiguous") or speaker in ambiguous:
            continue
        if len(speaker)>64 or _CONTROL.search(speaker):
            continue
        who=voices.setdefault(speaker,dict(speaker=speaker,count=0,self_forms=Counter(),register=Counter(),examples=[]))
        who["count"]+=1
        text=row["source"]
        if len(who["examples"])<3:
            who["examples"].append(dict(text=text[:152],location=row["place"]))
        who["self_forms"].update(set(_SELF.findall(text)))
        who["register"].update(t for t,p in _ENDINGS if re.search(p,text))
        for form,target in _forms(text):
            rel=calls.setdefault((speaker,form),dict(speaker=speaker,form=form,target=target,count=0,examples=[],translations=Counter()))
            rel["count"]+=1
            pair=address_pair(text,row.get("translation",""))
            if pair and pair[0]==form:
                rel["translations"][pair[1]]+=1
            if len(rel["examples"])<3:
                rel["examples"].append(dict(text=text[:135],translation=row.get("translation","")[:135],location=row["place"]))
    for rel in calls.values():
        rel["translations"]=dict(rel["translations"].most_common())
    for v in voices.values():
        v["register"]=dict(v["register"].most_common(3))
        v["self_forms"]=dict(v["self_forms"].most_common(3))
    return list(voices.values()),list(calls.values())


def voice_hints(voices, relations):
    result={}
    by_name=defaultdict(list)
    for rel in relations:
        if rel["count"]>=2:
            by_name[rel["speaker"]].append(rel["form"])
    for voice in voices:
        speaker=voice["speaker"]
        parts=[]
        for k,label in (("self_forms","常用自称"),("register","常见语气")):
            forms=[name for name,count in voice[k].items() if count>=2]
            if forms:
                parts.append(label+"、".join(forms))
        if by_name[speaker]:
            parts.append("反复使用的称呼"+"、".join(by_name[speaker][:4]))
        if parts:
            result[speaker]="，".join(parts)[:150]
    return result


def enrich(contexts,locations,*,ambiguous=(),suppressed=()):
    """Sakura sees source evidence only, never an adjacent character as the current speaker."""
    scenes=scene_rows(dict(source=s,location=p) for s,points in locations.items()
                      if isinstance(points,list) for p in points if isinstance(p,dict) and p.get("kind") in KINDS)
    faces=defaultdict(set)
    for scene in scenes:
        p=scene["location"]
        if p.get("face"):
            faces[scene["speaker"]].add(str(p["face"]))
    ambiguous=set(ambiguous)|{name for name,values in faces.items() if len(values)>1}
    voices,calls=profiles(scenes,ambiguous)
    hints=voice_hints(voices,calls)
    for row in scenes:
        text=row["source"]
        ctx=contexts.get(text)
        if (not isinstance(ctx,dict) or len(locations[text])!=1 or row["ambiguous"]
                or ctx.get("character") or row["kind"]!="message"):
            continue
        who=row["speaker"]
        parts=[]
        if who in hints and who not in suppressed:
            parts.append(hints[who])
        for field,label in (("previous","上句"),("following","下句")):
            if not row[field]:
                continue
            other=row[field][0]
            if who and other["speaker"] and who!=other["speaker"]:
                parts.append(f"{label}由{other['speaker'][:30]}说「{other['source'][:86]}」")
        if parts:
            ctx["对话线索"]="。".join(parts)[:300]
    return {"voices":voices,"relations":calls}


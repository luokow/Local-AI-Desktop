"""Narrow, auditable contrasts for two-clause game dialogue. No model access."""
import re


_REQUEST=re.compile(r"(^|[，,、。！!：:\s])((?:请|还|先|千万|一定|暂时|可|现在){0,3})(?:不要|别)(?=[一-鿿])")


def same_request(source,old,new):
    """Only compare synonymous imperatives. Never erase the negation itself."""
    if not re.search(r"ないで(?:ください|ね|よ|下さい)?[。！!…]*$",source):
        return False
    left,n=_REQUEST.subn(r"\1\2不要",old)
    right,m=_REQUEST.subn(r"\1\2不要",new)
    return old!=new and n==m==1 and left==right


def cause(source,translation):
    """Pair an explicit reason with its consequence. Neither implies the other's polarity."""
    src=re.fullmatch(r"([^、。！!？?]{1,36}?(?:ので|から))[、，,]?([^、。！!？?]{1,36}[。！!]*)",source)
    dst=re.fullmatch(r"((?:因为|由于|既然|因)[^，,。！!？?]{1,32}[，,](?:所以|因此|就)?)([^，,。！!？?]+[。！!]*)",translation)
    if not src or not dst or re.search(r"てから|でから|(?:か|んだ)から|からから|そうだから",src[1]):
        return None
    if not src[1].endswith("ので") and not re.search(r"(?:ない|なかった|る|く|す|む|う|た|い|です|だ|ます|ません)から$",src[1]):
        return None
    return src[2],dst[1],dst[2]


def equivalent_motion(source,translation):
    """Only normalize matched verbs for comparison, never for display or output."""
    if re.search(r"を出(?:ない|ません|なかった)[。！!]*$",source):
        match=re.fullmatch(r"((?:[^。！？!，,]{1,15}前)?(?:不|没|没有|不会|未)?)(离开|走出|出)([一-鿿]{1,8}[。！!]*)",translation)
        if match and not re.match(r"[去来现发门口卖]",match[3]):
            return match[1]+"离开"+match[3]
    direction=re.search(r"([東西南北])(?:へ|に)は?向か(?:わない|いません|わなかった)[。！!]*$",source)
    if direction:
        c="东" if direction[1]=="東" else direction[1]
        match=re.fullmatch(r"((?:不|没|没有|不会|未)?)(向|往|朝)("+c+r"(?:方|边)?(?:走|行|前进|去)[。！!]*)",translation)
        if match:
            return match[1]+"向"+match[3]
    return translation


# Subject and listener must both be explicit, and both predicates must be conserved.
_ASSIGN=re.compile(r"(?:(?P<label>[一-鿿ァ-ヺー]{1,12})(?P<open>『|「))?"
                   r"(?P<you>君|あなた|あんた|お前|おまえ)(?P<many>たち|達|ら)?[はが](?P<command>[^「」『』、。！？!?]{1,15})[。！!]"
                   r"(?:私|僕|俺|あたし|わたし|ぼく)[はが](?P<self>[^「」『』、。！？!?]{1,15})[。！!]*(?P<close>』|」)?")
_ROLES=(("戻れ|帰れ|帰って|戻って","戻る|帰る|戻ります|帰ります",r"回去|回来|返回|回家"),
        ("残れ|残って","残る|残ります",r"留下|留下来|留在这里"),
        ("進め|進んで","進む|進みます",r"前进|往前走|向前走"),
        ("行け|行って","行く|行きます",r"去|走|过去"),
        ("待て|待って","待つ|待ちます",r"等|等着|等候|等待"),
        ("休め|休んで","休む|休みます",r"休息|歇着|歇息"))
_CN_SPLIT=re.compile(r"(?P<label>[^：:，。！？!「」『』]{1,13}[：:]\s*)?(?P<you>你们|你|您)(?P<first>[一-鿿]{1,14})"
                     r"[。！!，,]我(?P<second>[一-鿿]{1,14})(?P<end>[。！!]*)")


def _role_matches(ja,zh,number):
    if ja.startswith("先に")!=zh.startswith("先"):
        return False
    return any(re.fullmatch(pair[number],ja.removeprefix("先に"))
               and re.fullmatch(pair[2],zh.removeprefix("先")) for pair in _ROLES)


def role_swap(source,old,new):
    m=_ASSIGN.fullmatch(source)
    if not m or {"『":"』","「":"」",None:None}.get(m["open"])!=m["close"]:
        return ""
    a,b=_CN_SPLIT.fullmatch(old),_CN_SPLIT.fullmatch(new)
    if (not a or not b or bool(m["label"])!=bool(a["label"]) or a["label"]!=b["label"]
            or a["you"]!=b["you"] or bool(m["many"])!=(a["you"]=="你们") or a["end"]!=b["end"]
            or a["first"]==a["second"] or (a["first"],a["second"])!=(b["second"],b["first"])):
        return ""
    if (_role_matches(m["command"],b["first"],0) and _role_matches(m["self"],b["second"],1)
            and not _role_matches(m["command"],a["first"],0)
            and not _role_matches(m["self"],a["second"],1)):
        return "说话人与听话人两项动作对调，人称、署名和动作原样保留"
    return ""


# Only one explicit subject and one negative subordinate clause. Anything removed
# from the old text must reappear as part of the same two actions.
_TWO=re.compile(r"(?P<actor>[ァ-ヺー]{2,12}|彼女|彼|私|僕|俺)[はが]"
                r"(?P<thing>[おご]?[一-鿿の々]{1,12})を(?P<verb>[一-鿿ぁ-ん]{1,8}?)ず(?:に)?"
                r"(?P<next>[一-鿿々のい]{1,12}(?:に|へ|を)[一-鿿ぁ-ん]{1,9}?(?:た|ました))[。！!]*")
_SUBJECT=re.compile(r"(?P<actor>[一-鿿·]{1,8}?)(?:没有|并未|没|未)(?P<denied>[一-鿿]{2,18})"
                    r"[，,](?:而是|却|并)?(?P<done>[一-鿿]{2,18})(?P<period>[。！!]*)")


def followup(source,old,new):
    src=_TWO.fullmatch(source)
    dst=_SUBJECT.fullmatch(new)
    if (not src or not dst or not old.startswith(dst["actor"])
            or not re.fullmatch(r"[一-鿿·]{2,34}[。！!]*",old) or old[len(old.rstrip("。！!")):]!=dst["period"]
            or re.search(r"ない|ずに済|なく|なかっ|[はがをに]|ず",src["verb"])
            or re.search(r"ない|ず|なく|なかっ|ほか|[はが]",src["next"])
            or re.search(r"不|没|未|并|拒绝|他人|又|之后|后来|从未|别|[她他]们",dst["denied"]+dst["done"]+old)):
        return None
    expected={"彼女":"她","彼":"他","私":"我","僕":"我","俺":"我"}.get(src["actor"])
    if expected and expected!=dst["actor"]:
        return None
    return src,dst


def _phrase(text):
    # Aspect and these equivalent forms never erase an object or a destination.
    text=text.removesuffix("了").replace("沿着","沿")
    text=re.sub(r"^(收进|放进|放入|收回|回到|走进|走过|回去|返回)了",r"\1",text)
    return re.sub(r"^(?:穿过|渡过)(?=桥)",r"过",text)


def confirmed_actions(source,old,new,witness):
    pair=followup(source,old,new)
    if (not pair or not isinstance(witness,dict) or set(witness)!={"actor","denied","done"}
            or not all(isinstance(v,str) and 0<len(v)<24 for v in witness.values())):
        return ""
    src,dst=pair
    def route(value):
        text=_phrase(value)
        if src["next"].startswith("川沿いを"):
            text=re.sub(r"^沿(?:着)?(?:河流|川|河)(?=跑|走|行|步行|前进|散步)","沿河",text)
        return text
    if witness["actor"]!=src["actor"] or route(witness["done"])!=route(dst["done"]):
        return ""
    first=_phrase(dst["denied"])
    # A longer verb already in the old translation can be retained verbatim.
    alternatives={first}
    if old.startswith(dst["actor"]+dst["denied"]):
        for full,short in (("打开","开"),("关上","关"),("撕碎","撕"),("撕破","撕"),("扔掉","扔"),("放下","放")):
            if first.startswith(full):
                alternatives.add(short+first[len(full):])
        # Do not change a verb in the draft. Accept a synonymous independent
        # reading only when the original Japanese predicate supports it too.
        aliases={"破ら":("撕碎","撕破","撕坏","撕"),
                 "捨て":("扔掉","丢掉","丢弃","扔","丢"),
                 "閉め":("关上","关掉","关闭","关"),"開け":("打开","开启","开")}
        choices=aliases.get(src["verb"],())
        verb=next((w for w in choices if first.startswith(w)),None)
        if verb and len(first)>len(verb):
            alternatives.update(w+first[len(verb):] for w in choices)
    if _phrase(witness["denied"]) not in alternatives:
        return ""
    body=_phrase(old[len(dst["actor"]):].rstrip("。！!"))
    if not body.startswith(first):
        return ""
    leftover=body[len(first):]
    if leftover and (len(leftover)>3 or not _phrase(dst["done"]).endswith(leftover)):
        return ""
    return "原句单独拆出的主语和两项动作均吻合，原有对象保留"


# An unambiguous object and a pair of opposite actions before the same continuation.
_SWITCHES=(
    ("火|焚き火|たき火","火|火焰|篝火","消し","つけ|点け|付け|起こし",
        r"(?:灭火|熄火|(?:熄灭|扑灭|灭掉){obj})",r"(?:点火|生火|(?:点燃|点起|燃起){obj})"),
    ("明かり|電気|灯り","灯|电灯|灯光","消し","つけ|点け|付け",
        r"(?:关|关掉|关闭|熄灭){obj}",r"(?:开|打开|点亮|开启){obj}"),
    ("窓","窗户|窗","閉め|閉じ","開け",r"(?:关|关上|关闭){obj}",r"(?:开|打开|开启){obj}"),
    ("扉|ドア|門","门|大门|房门","閉め|閉じ","開け",r"(?:关|关上|关闭){obj}",r"(?:开|打开|开启){obj}"),
    ("音量","音量","下げ","上げ",r"(?:调低|降低|减小){obj}",r"(?:调高|提高|增大){obj}"),
)


def first_action(source,old,new):
    if (len(source)>44 or len(old)>42 or len(new)>44
            or re.search(r"なけれ|ないと|ずには|なくて|ません|でない|ならない|ですか|ずとも|なかった|ずに済|ずにす|ても|なく|かもしれ|みたい|ようだ",source)
            or re.search(r"[「」『』。！？!?、，,：:;；]|ない[。！!]*$",source.rstrip("。！!"))):
        return ""
    before=re.fullmatch(r"([一-鿿]{1,14}?)(之后|以后|后)([一-鿿]{1,16})([。！!]*)",old)
    if not before or re.search("不|别|未|没|无需|拒绝|之后再|以后再",old):
        return ""
    case=re.fullmatch(r"[^はがを]{1,10}を(?:飲ま|食べ|開け|閉め|使わ|置か|捨て|読ま|買わ|売ら|呼ば|待た|見|着替え)"
                      r"(?:ずに|ないで)[^はがを]{1,10}を[^はがを]{1,10}[。！!]*",source)
    if case and new=="不"+before[1]+"，"+before[3]+before[4]:
        return "原文明确否定第一项，两个动作及对象都保留"
    if "てから" not in source or source.count("を")>2:
        return ""
    for obj,cn,negative,positive,off,on in _SWITCHES:
        for verb,correct,wrong in ((negative,off,on),(positive,on,off)):
            if not re.fullmatch(r"(?:"+obj+r")を(?:"+verb+r")てから[^はが]{1,24}[。！!]*",source):
                continue
            suffix="".join(before.groups()[1:])
            if not new.endswith(suffix):
                continue
            match1=re.fullmatch(wrong.format(obj="(?P<n>"+cn+")"),before[1])
            match2=re.fullmatch(correct.format(obj="(?P<n>"+cn+")"),new[:-len(suffix)])
            if match1 and match2:
                a,b=match1["n"] or "火",match2["n"] or "火"
                if a==b or {a,b}=={"火","火焰"}:
                    return "只校正先后动作中第一项的相反含义，保留对象与后续动作"
    return ""


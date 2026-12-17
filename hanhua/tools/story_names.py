"""Local name and identity evidence for positioned dialogue.

No imports, evaluation or execution of game statements. Keep the script id as
the key. A static caption is not a confirmed Chinese spelling.
"""
from __future__ import annotations

import ast
from collections import Counter,defaultdict
import re


_DEFINE=re.compile(r"^define[ \t]+([a-zA-Z_]\w*)[ \t]*=[ \t]*(.+)$")
_JA_NAME=re.compile(r"(?:[ぁ-ゖァ-ヺー一-鿿]{2,12}|[一-鿿])")
_PRONOUN=re.compile(r"^(?:我|你|他|她|它|咱|您|大家|自己|对方|两人|两位|那人|这位|那位)")
_CONNECTIVE=re.compile(r"^(?:这个|那个|这时|此时|于是|然后|只见|突然|一边|慢慢|可是)")
_LEFT=r"(?:^|[「『、，。！？\sはがをにともでへやの])"
_RIGHT=r"(?=(?:さん|ちゃん|くん|様|君|先輩)?(?:[にはがをのでもへ、，。！？」』\s]|だ(?:よ|ね)?[。！？」』\s]*$|$))"
CHECK_NAME="同一角色的译名待核"
CHECK_PERSON="跨场景指代待核"
_HONOR=r"(?:さん|ちゃん|くん|様|君|先輩)?"
_LITERAL_ROLE=r"(?:(?:私|わたし|僕|ぼく|俺|君|彼女|彼|あなた|うち)の)?(妹|姉|弟|兄|母|父|娘|息子|女性|男性|女の子|男の子|少女|少年)"
_FEMALE={"妹","姉","母","娘","女性","女の子","少女"}
_SUBJECT=re.compile(r"^[「『“\s]*(?:その後|それから|そうして|翌日|やがて|そして|すると|あれから|次の日)?[、，\s]*")
_ZH_SUBJECT=re.compile(r"^[「『“\s]*(?:(?:之后|后来|然后|于是|接着|翌日|第二天|那时|这时|就这样|对|没错|嗯|是的|是啊)[，,\s]*)?([他她])(?!们|俩|的|人)")
_ROLE_END=r"(?:だ|です|だった|でした|なんだ|なんです|なの|である)?(?:よ|ね|よね)?[。！!」』\s]*$"


def declaration(line,definitions):
    m=_DEFINE.match(line.rstrip())
    if not m:
        return
    key,expr=m.groups()
    # A second definition (even a dynamic one) invalidates the first.
    if key in definitions:
        definitions[key]=None
        return
    definitions[key]=None
    if len(expr)>512 or not expr.startswith("Character"):
        return
    if re.fullmatch(r"Character\(\s*None\s*(?:,\s*kind\s*=\s*(?:nvl|adv)\s*)?\)",expr):
        # Distinguish an explicitly unlabelled narrator from a dynamic caption.
        definitions[key]=""
        return
    try:
        call=ast.parse(expr,mode="eval").body
    except (SyntaxError,ValueError,RecursionError):
        return
    if (not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name)
            or call.func.id!="Character" or len(call.args)!=1
            or any(kw.arg not in ("color","who_color","image") or not isinstance(kw.value,ast.Constant)
                   or not isinstance(kw.value.value,str) for kw in call.keywords)):
        return
    arg=call.args[0]
    if (isinstance(arg,ast.Constant) and isinstance(arg.value,str)
            and _JA_NAME.fullmatch(arg.value) and arg.value not in ("わたし","あなた","ぼく","おれ","自分","彼女","私","俺","僕","彼","君")):
        definitions[key]=arg.value


def _prefixes(refs):
    """Require two different parallel lines with the same initial characters.

    These are other mentions, not inferred identities or glossary entries.
    Avoid quadratic comparisons even in games with a single narrator.
    """
    pairs=defaultdict(set)
    for s,z in refs:
        if _PRONOUN.match(z) or _CONNECTIVE.match(z):
            continue
        match=re.match(r"[一-鿿]{2,6}",z)
        if not match:
            continue
        # A shared predicate is not part of a name. If two sentences use
        # exactly the same predicate, do not extend the match past its onset.
        lead=re.split(r"(?<=..)(?:是|也|在|正|把|将|已|还|又|就|被|的|要|会|向|从|和我|对我)",match[0],1)[0]
        for end in range(2,len(lead)+1):
            pairs[lead[:end]].add(s)
    return {p:src for p,src in pairs.items() if len(src)>=2}


def _sentences(row,topic):
    # Only use aligned sentence starts, never a neighbouring scene. Refuse
    # to align fragments when the translation has joined or split a sentence.
    if topic.match(row["source"]):
        yield row["source"],row["translation"]
        return
    left=row["source"].split("。")
    right=row["translation"].split("。")
    if len(left)==len(right):
        for src,dst in zip(left[1:],right[1:]):
            if topic.match(src.strip()):
                yield row["source"],dst.strip()


def _place(row):
    place=row.get("place","")
    if isinstance(place,dict):
        return f"{place.get('file','')} · {place.get('owner','')} · 指令 {place.get('index','')}"
    return place


def _identity(name,refs,topic,answers):
    """Only a positive, explicit introduction is a source of identity.

    A title, a first-person preference, a name's spelling and a Chinese
    pronoun are never evidence. Conflicting routes cannot outvote each other.
    """
    role=re.compile(re.escape(name)+_HONOR+r"(?:は|が|って)" + _LITERAL_ROLE+_ROLE_END)
    apposition=re.compile(_LITERAL_ROLE+"の"+re.escape(name)+_HONOR+r"(?=[はがをに、。]|$)")
    named=re.compile(r"(彼女|彼)の(?:名前|名)は"+re.escape(name)+_ROLE_END)
    evidence={}
    for r in refs:
        s=r["source"].lstrip("「『 ")
        match=role.fullmatch(s) or apposition.match(s)
        if match:
            pronoun="她" if match[1] in _FEMALE else "他"
            evidence.setdefault(pronoun,(r,match[1]))
        elif match:=named.fullmatch(s):
            evidence.setdefault("她" if match[1]=="彼女" else "他",(r,match[1]))
    if not evidence:
        return
    replies={id(r) for r in answers}
    for row in refs+answers:
        src=row["source"]
        if (not _ZH_SUBJECT.match(row["translation"]) or
                not topic.match(src[_SUBJECT.match(src).end():]) and id(row) not in replies
                or re.search(r"(?:彼女|彼|私|君|僕|俺|妹|姉|兄|弟|母|父|先生)[はがにを]",src[len(name):])):
            continue
        if len(evidence)>1:
            row["identity_conflict"]=True
            continue
        pronoun,(example,relation)=next(iter(evidence.items()))
        if (src==example["source"] or row.get("ambiguous_voice")
                or re.search(r"[はが].{0,14}(?:に|から).{0,12}(?:られ|され|させ)",src)):
            continue
        row["pronoun"]=pronoun
        row["continuity"]=dict(name=name,relation=relation,source=example["source"][:140],place=_place(example))
        row["auto_allowed"]=False


def person_problem(row,text):
    if row.get("identity_conflict"):
        return "不同原句对同名人物的身份说明有冲突，请核对当前场景。"
    if (p:=row.get("pronoun")) and (z:=_ZH_SUBJECT.match(text)) and z[1]!=p:
        fact=row["continuity"]
        return f"原作曾明确「{fact['name']}」是「{fact['relation']}」。请核对此处的「{z[1]}」是否应为「{p}」。"
    return ""


def unknown_pronoun(row):
    if row.get("pronoun") or row.get("identity_conflict") or len(row.get("name_hints",{}))!=1:
        return ""
    name=next(iter(row["name_hints"]))
    z=_ZH_SUBJECT.match(row["translation"])
    if z and re.match(re.escape(name)+_HONOR+"[はが]",row["source"][_SUBJECT.match(row["source"]).end():]):
        return f"原句写明「{name}」，已有线索不足以确认「{z[1]}」的用法。暂留现译，请结合人物设定核对。"
    return ""


def pronoun_draft(row):
    old=row["translation"]
    if row.get("pronoun") and person_problem(row,old):
        z=_ZH_SUBJECT.match(old)
        return old[:z.start(1)]+row["pronoun"]+old[z.end(1):]
    return ""


_HEAD=re.compile(r"^(?:\{[^{}]*\})*([一-鿿]{2,4}[ぁ-ゖァ-ヺー]{2,5}?)(?:は|が|も)")
_RENDERING=re.compile(r"^(?:\{[^{}]*\})*([一-鿿]{3,7}?)(?=[，。！？、\s]|[走笑说问看向在正把被从对又也已却仍才要就]|"
                      r"感觉|满足|总是|一[走转拐看]|回头|转身|离开|站在|点头)")


def renpy_spelling_conflicts(rows,narrators=()):
    """Surface conflicting sentence subjects, without choosing a name or resolving a speaker."""
    groups=defaultdict(list)
    for row in rows:
        speaker=row.get("speaker")
        if (row.get("format")!="rpy" or row.get("kind")!="message" or row.get("ambiguous")
                or row.get("global_text") or (speaker and speaker not in narrators)):
            continue
        head=_HEAD.match(row["source"])
        rendering=_RENDERING.match(row["translation"])
        if head and rendering and not _PRONOUN.match(rendering[1]) and not _CONNECTIVE.match(rendering[1]):
            groups[head[1],rendering[1][:2]].append((row,rendering[1]))
    for (name,_),items in groups.items():
        # Do not treat arbitrary different continuations of a shared name as variants.
        if len({row["source"] for row,_ in items})<3 or len({value[2] for _,value in items})<2:
            continue
        support=defaultdict(set)
        for row,value in items:
            support[value].add(row["source"])
        if not any(len(sources)>=2 for sources in support.values()):
            continue
        examples={}
        for row,value in items:
            examples.setdefault(value,_place(row))
        sample=list(examples.items())[:3]
        for row,_ in items:
            row["spelling_conflict"]=True
            row["auto_allowed"]=False
            row.setdefault("name_hints",{}).setdefault(name,"")
            row["subject_variants"]=(name,sample)


def annotate(rows,definitions,*,spellings=None,answer_to=None):
    counts=Counter(definitions.values())
    labels={k:v for k,v in definitions.items() if v and counts[v]==1}
    if not labels:
        return
    by_first=defaultdict(list)
    subjects={}
    for name in labels.values():
        if not _JA_NAME.fullmatch(name):
            continue
        by_first[name[0]].append((name,re.compile(_LEFT+re.escape(name)+_RIGHT)))
        subjects[name]=re.compile(re.escape(name)+_HONOR+"[はが]")
    found=defaultdict(list)
    answers=defaultdict(list)
    mentions=Counter()
    topics=defaultdict(list)
    for row in rows:
        if row.get("global_text") or row.get("ambiguous") or row.get("format","rpy")!="rpy":
            continue
        if spellings is None:
            if caption:=labels.get(row["speaker"]):
                row["label"]=row["source_caption"]=caption
            for other in row["previous"]+row["following"]:
                other["speaker"]=labels.get(other["speaker"],other["speaker"])
        source=row["source"]
        if len(source)>700 or row["kind"]!="message":
            continue
        if answer_to and (who:=answer_to(row)) in subjects and _ZH_SUBJECT.match(row["translation"]):
            answers[who].append(row)
        for ch in sorted(set(source) & by_first.keys()):
            for name,pattern in by_first[ch]:
                if pattern.search(source) or (re.search(r"(?:名前|名)[はが]",source) and
                        source.rstrip("。！？」』… ").endswith(name)):
                    found[name].append(row)
                    mentions[id(row)]+=1
                    topics[name].extend(_sentences(row,subjects[name]))
    for name,refs in found.items():
        replies=[r for r in answers[name] if not mentions[id(r)]]
        _identity(name,[r for r in refs if mentions[id(r)]==1],subjects[name],replies)
        places={r["source"]:_place(r) for r in refs}
        candidates=_prefixes(topics[name])
        # Many unrelated prefixes give no useful translation clue.
        if len(candidates)>16:
            candidates={}
        competing=sorted(k for k in candidates if not any(v.startswith(k) and v!=k for v in candidates))
        examples={key:sorted(values)[:3] for key,values in candidates.items()}
        for row in refs:
            # A held-out comparison must not be told which candidate was
            # the current translation. Require support outside this source.
            options=[value for value,sources in candidates.items()
                     if len(sources)-int(row["source"] in sources)>=2]
            # Prefer the form shared by the most distinct utterances, then
            # the longest one with that same support (not a verb shared by two).
            def support(p):
                return len(candidates[p])-int(row["source"] in candidates[p]),len(p)
            best=max(options,key=support,default="")
            if any(not (best.startswith(p) or p.startswith(best)) for p in options):
                best=""
            # A card used for this location or the work's unambiguous title
            # is stronger than a frequent machine translation. Both are hints.
            title=row.get("role_terms",{}).get(name) or (spellings or {}).get(name)
            if len(competing)>1 and not title:
                # Two established renderings are a conflict even when the
                # current line would break a tie in either direction.
                best=""
                row["spelling_conflict"]=True
                row.setdefault("name_hints",{})[name]=""
                row["auto_allowed"]=False
                continue
            if (spellings is not None and not row.get("continuity") and not row.get("identity_conflict")
                    and (not (title or best) or (title or best) in row["translation"])):
                # Preserve the existing RPG Maker transfer/negation checks
                # when no new identity evidence is needed.
                continue
            if title:
                best=title
                row.setdefault("name_sources",{})[name]=["本作角色档案或署名"]
            elif best:
                row.setdefault("name_sources",{})[name]=[places[s] for s in examples[best]
                                                        if s!=row["source"] and places[s]][:2]
            row.setdefault("name_hints",{})[name]=best
            row["auto_allowed"]=False
            # An initial 我 often translates the speaker, not the named
            # object in "I am waiting for ...". Only exempt a subject pronoun.
            subject=subjects[name].match(row["source"][_SUBJECT.match(row["source"]).end():])
            if (best and best not in row["translation"] and
                    not (subject and _PRONOUN.match(row["translation"]))):
                row["name_check"]=True


_WHO=re.compile(r"^[「『]?([一-鿿ァ-ヺー]{1,10})を[^。！？?]{1,25}のは(?:誰|だれ)(?:ですか|だ|なの)?[?？][」』]?$")
_REPLY=re.compile(r"[「『]?([一-鿿ァ-ヺー]{2,10})(?:です|だよ|だ)[。！]?[」』]?")
_NICKNAME=re.compile(r"([一-鿿ァ-ヺー]{2,10})のことを(?:皆|みんな|みな)?「([ぁ-ゖァ-ヺー一-鿿]{2,12})」と呼(?:ぶ|びます|んでいる)[。！]?")


def named_reply(question,answer):
    return _WHO.fullmatch(question["source"]) and _REPLY.fullmatch(answer["source"])


def renpy_references(rows,pairs):
    """Use a literal introduction or an unambiguous scene transition, for review only."""
    def supported(row,name):
        if (row.get("branch_local") or row.get("spelling_conflict") or row.get("identity_conflict")
                or len(set(row.get("name_sources",{}).get(name,())))<2):
            return ""
        return row.get("name_hints",{}).get(name,"")

    direct=[r for r in rows if r.get("format")=="rpy" and r["kind"]=="message"
            and not r.get("ambiguous") and not r.get("global_text")]
    aliases=defaultdict(list)
    others=defaultdict(set)
    for r in direct:
        for name in r.get("name_hints",{}):
            if zh:=supported(r,name):
                others[zh].add(name)
        if m:=_NICKNAME.fullmatch(r["source"]):
            aliases[m[2]].append((m[1],r))
    readings=defaultdict(set)
    for zh,owners in others.items():
        if len(owners)==1:
            readings[next(iter(owners))].add(zh)
    known={}
    for alias,entries in aliases.items():
        if len(entries)!=1:
            continue
        name,intro=entries[0]
        zh=supported(intro,name)
        quote=re.findall(r'[「“"]([一-鿿·]{2,8})[」”"]',intro["translation"])
        if (zh and len(quote)==1 and zh in intro["translation"] and alias!=name and alias not in readings
                and not re.search(r"不叫|别叫|并非|不是",intro["translation"])):
            known[alias]=(name,quote[0],intro)
    links={a["id"]:(q,a) for q,a in pairs if named_reply(q,a)}
    for row in direct:
        if not row.get("branch_local") and (call:=re.match(
                r"^([ァ-ヺー一-鿿]{2,12})に(?:声を(?:かけ|掛け)られた|呼ばれた)([ァ-ヺー一-鿿]{2,12})[はが]",row["source"])):
            first,second=call.groups()
            if first!=second and len(readings[first])==len(readings[second])==1:
                row["call_roles"]=(next(iter(readings[first])),next(iter(readings[second])))
        if row.get("branch_local") or row.get("name_hints") or row.get("ambiguous_voice"):
            continue
        src,text=row["source"],row["translation"]
        prior=row.get("previous")
        pair=links.get(prior[0].get("id")) if prior else None
        if pair and row["speaker"] and row["speaker"]==pair[1]["speaker"]:
            question,answer=pair
            obj=_WHO.fullmatch(question["source"])[1]
            name=_REPLY.fullmatch(answer["source"])[1]
            target=supported(answer,name)
            lead=re.match(r"^是?([一-鿿·]{2,8}?)(?=把|将|已经|正在|亲自)",text)
            if (target and target in answer["translation"] and target not in text and lead
                    and re.match(r"^(?:彼女|彼)[はが]"+re.escape(obj)+"を",src)
                    and len(others.get(lead[1],()))==1 and name not in others[lead[1]]):
                row["reference_hint"]=dict(flag=CHECK_PERSON,place=_place(question),
                    reason=f"换场前问「{question['source']}」，回答「{answer['source']}」。下一句仍提到「{obj}」，请核对是否指「{target}」。",
                    proposal=text[:lead.start(1)]+target+text[lead.end(1):])
                row["auto_allowed"]=False
        if not known or "reference_hint" in row:
            continue
        match=re.match(r"^([ぁ-ゖァ-ヺー一-鿿]{2,12}?)[はが]",src)
        if not match or match[1] not in known:
            continue
        name,target,intro=known[match[1]]
        if target in text or _ZH_SUBJECT.match(text):
            continue
        row["reference_hint"]=dict(flag=CHECK_NAME,place=_place(intro),
            reason=f"原作有「{intro['source']}」，该句将「{match[1]}」译为「{target}」。请核对此处的昵称。")
        row["name_hints"]={match[1]:target}
        row["name_check"]=True
        row["auto_allowed"]=False


_SHORT_INTRO=re.compile(r"([一-鿿ァ-ヺー]{2,10})の(?:愛称|あだ名|ニックネーム)は([ぁ-ゖァ-ヺー一-鿿]{2,12})(?:です|だ|だよ)[。！]?")
_SHORT_ZH=re.compile(r"([一-鿿·]{2,10})的(?:昵称|绰号|外号|小名)是([一-鿿·]{2,8})[。！]?")


def renpy_introductions(rows,definitions,continuations):
    """A character mentioned only in dialogue need not have a Character definition.

    Follow one uninterrupted run and at most one unique jump. Both spellings
    need corroboration outside the introduction. Never establish a glossary.
    """
    spoken={r["id"]:r for r in rows if r.get("format")=="rpy" and r["kind"]=="message"
            and not any(r.get(k) for k in ("branch_local","global_text","ambiguous","ambiguous_voice"))}
    introductions=[]
    owners=Counter()
    for r in spoken.values():
        if m:=_SHORT_INTRO.fullmatch(r["source"]):
            owners.update(m.groups())
            if z:=_SHORT_ZH.fullmatch(r["translation"]):
                introductions.append((r,m.groups(),z.groups()))
    captions=Counter(definitions.values())
    for intro,(full,short),(name,nick) in introductions:
        if (name==nick or any(owners[k]!=1 or captions[k] for k in (full,short))
                or _PRONOUN.match(name) or _PRONOUN.match(nick)):
            continue
        # The same straight-line context supplies the independent mentions.
        prior=spoken.get(intro["previous"][0]["id"]) if intro["previous"] else None
        if not (prior and re.match(re.escape(full)+_HONOR+"[はが]",prior["source"])
                and prior["translation"].startswith(name)):
            continue
        current=intro
        seen={intro["id"]}
        crossed=confirmed=False
        last=None
        while True:
            if current["following"]:
                key=current["following"][0]["id"]
            elif not crossed and current["id"] in continuations:
                crossed=True
                key=continuations[current["id"]]
            else:
                break
            row=spoken.get(key)
            if not row or key in seen or _SHORT_INTRO.fullmatch(row["source"]):
                break
            seen.add(key)
            src,text=row["source"],row["translation"]
            is_alias=bool(re.match(re.escape(short)+_HONOR+"[はが]",src))
            if is_alias and not confirmed:
                if not text.startswith(nick):
                    break
                confirmed=True
            if (not row.get("reference_hint") and not row.get("name_hints") and
                    not _PRONOUN.match(text) and name not in text and nick not in text):
                if confirmed and (is_alias or re.match(re.escape(full)+_HONOR+"[はが]",src)):
                    label,target=(short,nick) if is_alias else (full,name)
                    row["reference_hint"]=dict(flag=CHECK_NAME,place=_place(intro),
                        reason=f"前文「{intro['source']}」译为「{intro['translation']}」。请核对本句是否沿用「{target}」。")
                    row["name_hints"]={label:target}
                    row["name_check"]=True
                    row["auto_allowed"]=False
                elif (last and continuations.get(current["id"])==key and named_reply(last,current)
                        and _REPLY.fullmatch(current["source"])[1]==full and name in current["translation"]
                        and row["speaker"] and row["speaker"]==last["speaker"]
                        and row["speaker"]!=current["speaker"]):
                    obj=_WHO.fullmatch(last["source"])[1]
                    caption=definitions.get(row["speaker"])
                    if (caption and captions[caption]==1 and caption not in (full,short)
                            and re.match(re.escape(caption)+r"(?=在|把|将|从|是|什么时候|哪里|为何|怎么)",text) and re.match(
                                r"^(?:彼女|彼)[はが](?:(?:どこ|いつ|どちら)(?:で|から|に)?)?"+re.escape(obj)+"を",src)):
                        row["reference_hint"]=dict(flag=CHECK_PERSON,place=_place(last),
                            proposal=name+text[len(caption):],
                            reason=f"前一场问「{last['source']}」，答「{current['source']}」。提问者接着问同一个「{obj}」，请核对代词是否仍指「{name}」。")
                        row["auto_allowed"]=False
            last,current=current,row


def renpy_address_drift(row,proposal):
    """Do not replace just the nickname a character uses on the very next line."""
    if (row.get("format")!="rpy" or row.get("kind")!="message" or row.get("role_terms")
            or row.get("name_check") or row.get("spelling_conflict") or row.get("ambiguous")
            or row.get("reference_hint") or len(row.get("following",()))!=1):
        return False
    direct=row["following"][0]
    name=re.fullmatch(r"[「『]?([ぁ-ゖァ-ヺー一-鿿]{2,10})[」』]?と呼んで(?:ね|ください)?[。！]?",direct["source"])
    nick=re.fullmatch(r"(?:请)?叫我[“「]?([一-鿿·]{2,8}?)[”」]?(?:吧|就好|就行)?[。！]?",direct["translation"])
    if not name or not nick or not re.search(_LEFT+re.escape(name[1])+"[はが]",row["source"]):
        return False
    old=row["translation"]
    if old.count(nick[1])!=1 or nick[1] in proposal:
        return False
    left,right=old.split(nick[1])
    return (right.startswith("是") and
            bool(re.fullmatch(re.escape(left)+r"[一-鿿·]{2,8}"+re.escape(right),proposal)))


def same_address(row,proposal):
    """Keep optional さん or a change of voice only when all other content is accounted for."""
    old=row["translation"]
    if row.get("format")!="rpy" or row.get("name_check") or row.get("spelling_conflict"):
        return False
    if (re.search(r"さん(?:です|だ)?[。！!」』]*$",row["source"])
            and re.sub(r"(?<=[一-鿿])(?:先生|女士|小姐)(?=[。！!」』]*$)","",proposal)==old):
        return True
    if not row.get("call_roles"):
        return False
    actor,listener=map(re.escape,row["call_roles"])
    match=re.fullmatch(actor+r"(?:喊|叫)了(?:一声|一下)[，,]"+listener+r"(.+)",old)
    if not match:
        return False
    variant=re.fullmatch(r"(?:被"+actor+r"(?:喊|叫)(?:住|到)的"+listener+
                         r"|"+actor+r"(?:喊|叫)了"+listener+r"[，,]"+listener+r")(.+)",proposal)
    normalize=lambda s:re.sub(r"^(?:就|便)(?=.{2})","",s)
    return bool(variant and normalize(variant[1])==normalize(match[1]))


def mark(row):
    if hint:=row.get("reference_hint"):
        row["flags"].append(hint["flag"])
        return
    if row.get("name_check") or row.get("spelling_conflict"):
        row["flags"].append(CHECK_NAME)
    if row.get("bridge") or person_problem(row,row["translation"]):
        row["flags"].append(CHECK_PERSON)
        row["auto_allowed"]=False


def notes(row,*,locations=False):
    result=[]
    for name,variant in row.get("name_hints",{}).items():
        if row.get("reference_hint"):
            continue
        if row.get("subject_variants",("",))[0]==name and not variant:
            examples=row["subject_variants"][1]
            text="「"+name+"」对应的句首有不同写法，请核对是否为同一人。"
            result.append(text+"\n"+" / ".join(v+(" · "+p if locations and p else "") for v,p in examples))
            continue
        where=row.get("name_sources",{}).get(name,[])
        text=(f"「{name}」是原作角色名。" if variant else f"「{name}」与原作角色同名，请结合这句判断用法。")
        if variant:
            if where==["本作角色档案或署名"]:
                text+=f"本作角色档案或署名使用「{variant}」。"
            else:
                text+=f"另有至少两句以「{variant}」开头，译名仅供参考。"
            if locations and where:
                text+="\n"+" / ".join(where)
        result.append(text)
    return result

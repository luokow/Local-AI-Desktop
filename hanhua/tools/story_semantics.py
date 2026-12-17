"""Syntactic cues for the lightweight Japanese dialogue pass, never write authority."""
from __future__ import annotations

import re
from dataclasses import dataclass

import story_context as sc
import story_names


# Do not invalidate a player's entire review when a narrow reading rule changes.
REVISION = 2
_END = " \t　。!?！？…」』”\""
_OWNER = re.compile(r"(?:彼女|彼(?!女)|私|僕|俺|わたし|ぼく|君|あなた|あたし|お前|兄|姉|弟|妹|父|母|先生|先輩|[ァ-ヺー]{2,10})の(?=[ぁ-んァ-ヺ一-鿿])")
_ACTOR = re.compile(r"(?:^|[、，,「『])\s*(私|僕|俺|わたし|ぼく|君|あなた|あたし|お前|彼女|彼|兄|姉|弟|妹|父|母|先生|先輩|[一-鿿]{2,6}(?=[はが][^。！？]{0,25}(?:私|僕|俺|わたし|君|彼女|彼)[をに])|[ァ-ヺー]{2,10})[はが]")
_RECEIVE = re.compile(r"(?:(?:て|で)(?:もら|貰|いただ|頂)|受け取|受けと|借り|教わ)")
_GIVE = re.compile(r"(?:て|で)(?:くれ|あげ|やっ|くださ|下さ)|手渡|貸し|貸す")
_PASSIVE = re.compile(r"(?:に|から)[^。！？、]{1,18}(?:られ|され|われ|まれ|ばれ|たれ|かれ|がれ)(?:た|ました|て|る|な|ます)")
_CAUSE = re.compile(r"(?:に|を)[^。！？、]{1,18}(?:させ|たせ|かせ|らせ|ませ|わせ)(?:た|ました|て|る|な|ます)")
_PAIRED = re.compile(r"(?:私|僕|俺|わたし|ぼく|君|あなた|あたし|お前|彼女|彼|父|母|兄|姉|弟|妹)(?:に|を|から|と|が|は)")
# The order matters. ないでくれる？ includes a negative action and a polite
# request; なくてはいけない is an obligation, not a prohibition.
_REQUEST = re.compile(r"(?<!つ)ないで(?:くれ(?:る|ませんか|ない(?:か)?)?|くださ(?:い|いませんか)|下さい|ほしい|欲しい|もらえ(?:る|ない(?:か)?|ませんか))?(?:ね|よ|な|よね)?$")
_OPTION = re.compile(r"(?:なくて(?:も)?|ないで(?:も)?|ずとも)(?:いい|良い|大丈夫|かまわない|構わない|かまいません|構いません)|必要は(?:ない|ありません)")
_MUST = re.compile(r"(?:なくては|なければ|ないと|なきゃ|なくちゃ)(?:ならない|いけない|いけません|なりません|だめ|ダメ)|ざるを得|なくちゃ$|なきゃ$")
_FORBID = re.compile(r"(?:ては|では|ちゃ|じゃ)(?:いけない|いけません|ならない|なりません|駄目|ダメ|だめ)(?:です|よ|ぞ|ね|わ)?$")
_POLITE = re.compile(r"(?:て|で)(?:くれ|もらえ|くださ|いただけ|下さ)(?:ない|ません|いません)(?:か|かな|でしょうか|の|だろうか)?$")
_INDIRECT = re.compile(r"わけ(?:では?|じゃ)(?:な|ありませ)|ことはな|ないこともな|ないとは|ないでもな|ないはずがな|ないわけ|とは限らな|ずにはいられ|しかな(?:い|かった)|しかありません")
_RETURN = re.compile(r"先に[^。「」『』、，,]{0,18}(?:帰|戻)っていて(?:ね|よ|ください|下さい|くれ)?$")
DESTINATION = re.compile(r"(?:駅|学校|公園|店|家|空港|宿|街|町|村|病院|図書館|会場|教室|事務所|部屋|会社|城|海岸|港)まで(?=行っ|歩い|走っ|来[てた]|向かっ|戻っ|帰っ)")
_DECLINE = re.compile(r"(?:なんか|の方)?は(?:もう)?(?:いい|結構|大丈夫)(?:から|ので)[、，,]?")
_PREPARE = re.compile(r"(?:て|で)おいて(?:ね|よ|ください|下さい|くれ|ほしい)?$")
_TELL = re.compile(r"(?:教え|伝え|知らせ|話し|聞い|貸し|預け|渡し|見せ|頼ん)(?:て|で)(?:い?ない|いません|なかった|いなかった)")
_WITHOUT = re.compile(r"(?:何も|何一つ|誰にも|何にも)[^。！？、]{0,10}(?:ずに|ないで|ず、)")
_FIRST = re.compile(r"(?:^|[、，,「『])\s*(?:私|僕|俺|わたし|ぼく|あたし)[はが]")
_RELATIVE_AS_ACTOR = re.compile(r"(?:^|[，,「『“])(?:妈妈|爸爸|哥哥|姐姐|弟弟|妹妹|父亲|母亲|老师|店主|老板|她|他)(?![的们俩])")
_NOT_DO = re.compile(r"不要|别(?!人|的|离|处|名|样|说是)|莫要|莫再|请勿|切勿|不许|禁止|不可|不得|不准|不能|不可以|不让|千万不|先不|暂时不|勿|休想|且慢|住手|停下")
_UNNECESSARY = re.compile(r"不必|不用|无需|没必要|不需要|无须|用不着|不一定要|不.{1,12}也(?:可以|行|成|没关系)")
_PROHIBITED = re.compile(r"不许|禁止|严禁|不得(?!不)|不准|不可(?:以)?|不允许|千万别|切勿")

_BOUND = re.compile(r"(ない|ぬ)?わけには(?:いかない|いきません|行かない|行きません)")
_ALTERNATIVE = re.compile(r"(?:^|のは|[、，,「『]|今日は|今度は)(私|僕|俺|彼女|彼|あたし|わたし|ぼく|君|[ァ-ヺー一-鿿]{1,8})(?:では|じゃ)なく(?:て)?(?!も|ても)[、，,\s]*([^。、，！？]{1,20})")
_SENDER = re.compile(r"^(?:[「『])?([ぁ-んァ-ヺー一-鿿]{1,8})[はが]([ぁ-んァ-ヺー一-鿿]{1,8}?)(?:に|から)")
_WHILE = re.compile(r"まで[、，,\s]*(?:(?:ここ|そこ|この場|その場)(?:を|から|で|に))?(?:動く|行く|離れる|進む|出る)な(?:よ|ぞ)?$")
_VOICE_Q = re.compile(r"のは([ァ-ヺー一-鿿]{1,10}?)(?:なの|ですか|か|なのか)?[？?][」』]?[\s　]*$")
_YES = re.compile(r"^[「『\s]*(?:うん|はい|ええ|そう(?:です|だよ|だね)?)[。、「」！、，, ]")
_GUESS = re.compile(r"^[「『“\s]*([他她我你])([们]?)(?![的俩])")
_NOTICE = re.compile(r"请(?:勿|不要|别)|禁止|切勿|严禁|不得(?!不)|不许|不准")
_REPEATED_NEG = re.compile(r"不能不|不得不|不可以不|不可不|不能没有|不去不|非[^，。！？]{1,12}不可")
_NEGATED_DUTY = re.compile(r"不能|不可以|不可|不准|不许|别(?!人|的|扭)|严禁|禁止|不得")
_PROFESSION = re.compile(r"医生|大夫|医师|医者")
_ACTOR_Q = re.compile(r"(?:^|[、，,「『])((?:お?[父母兄姉弟妹](?:さん|ちゃん|様|さま)?|[一-鿿]{2,5}|[ァ-ヺー]{2,10}))が[^、，。！？?]{1,22}(?:た|だ)(?:の|んですか|のですか|のか)?[？?][」』]?\s*$")
_CONDITION = re.compile(r"ないと(?:[、，,]\s*)?(?!は|いけな|ならな|駄目|だめ|ダメ|言え)[^。、，！？]{1,26}(?:ない|ません|ぬ)(?:よ|ね|ぞ|よね|んだ|の|から)?$")
_NO_RESULT = re.compile(r"(?:就|便|将|反而|才|会)(?:再也|都|会)?(?:不能|无法|没法|不准|不可以|不许|没办法|做不到|进不|去不|来不|赶不)")
_LEARNER = re.compile(r"(?:^|[、，,「『])(?:私|僕|俺|わたし|ぼく|あたし)に[^。、，！？]{0,18}を教え(?:た|てくれた|てくださった|ました)")
_CUSTODY = re.compile(r"(?:私|僕|俺|わたし|ぼく|あたし)[はが][^。、，！？]{1,14}から[^。、，！？]{0,12}預か(?:った|って|りま|る)")
_EXCLUDED_SELF = re.compile(r"(?:のは|^|[、，,「『])(?:私|僕|俺|わたし|ぼく|あたし)(?:では|じゃ)なく(?:て)?[、，,\s]*[ァ-ヺー一-鿿]")
_POLARITY_WORD = re.compile(r"不|没|无|未|别|除非|否则|必须|才(?:能|可以)|只有|免得|方可|禁|无法")
_REQUIRED = re.compile(r"必须|(?<![记值觉晓懂不])得(?:先|从|赶|去|来|把|在|回|马上|立刻|做|走|说|停|放)|需要|务必|非[^，。！？]{1,12}不可|一定要")
_UNNAMED_PAST = re.compile(r"^[「『\s]*(?:(?:たった)?今|さっき|もう|先に|昨日|とっくに)?[、，,\s]*(?:行った|帰った|戻った|走った|出た|来た|着いた|寝た|起きた|死んだ|笑った|泣いた)(?:よ|ね|ぞ|わ|の|んだ|そうだ)?$")
_INCOMING = re.compile(r"(?:^|[「『、，,\s])((?:お?[父母兄姉弟妹](?:さん|ちゃん|様|さま)?|先輩|先生|[一-鿿]{1,4}(?:さん|君|様|長|くん)|[ァ-ヺー]{2,10}(?:さん|様)?))から(?:の)?(?:お?電話|手紙|メール|連絡|便り|贈り物|伝言|メッセージ|着信)")
_PAREN_PERSON = re.compile(r"[（(【\[]\s*(?:[他她你我]们?|别人|某人|某某|其他人|对方|未知|待定|说话者)\s*[）)】\]]")
_FEASIBLE = re.compile(r"ない(?:距離|量|重さ|広さ|長さ|値段|時間|速さ|高さ|大きさ|数)(?:では|じゃ)(?:ない|ありません)")
_WAIT_RETURN = re.compile(r"(?:帰る|戻る)まで(?!に)[^。！？「」『』]{0,18}待(?:つ|ちま(?:す|した)|って(?:いて|て|いま(?:す|した))?)(?:ね|よ|ください|下さい|くれ)?$")
_AFTER_RETURN = re.compile(r"(?:回来|回去|回家|回到[^，。！？]{1,8}?|返回|归来)(?:了)?(?:以|之)?后[^。！？]{0,14}(?:等|待命|守候)")
_DEPART = re.compile(r"(?:离开|出发|出门|走)(?:以|之)?前.{0,15}(?:等|待命|守候)|等(?:到|着)?[^，。！？]{0,10}(?:离开|出发|出门|走)(?:[吧哦呀呢啊。！!」』]|$)")
_PARTIAL = re.compile(r"まだ[^、，。！？]{0,12}(?:全部|すべて|全て)[^、，。！？]{0,18}わけ(?:では|じゃ)(?:ない|ありません)")
_HELPED = re.compile(r"(?:て|で)(?:もら|貰|いただ|頂)")
_MEDICAL = re.compile(r"病院|手術|病気|入院|診[療察]|[診治]て|医[師者院]|診る|怪我|薬を|白衣|看護|治療")


@dataclass(frozen=True, slots=True)
class Focus:
    intent: str
    cues: tuple[str, ...]


def focus(source):
    """Describe the source, independently of either Chinese candidate."""
    if len(source)>700:
        return None
    text=source.rstrip(_END)
    notes=[]
    intent=""
    if _REQUEST.search(text):
        intent="stop"
        notes.append("句末ないで请求对方不做该动作。まだ时为暂时劝止，可用‘先别’。区分催促、尚未发生和没有必要。")
        if "遅くならないで" in text:
            intent="late"
            notes.append("遅くならないで是叮嘱‘别太晚’。不要改成说话人等待了多久。")
    elif bound:=_BOUND.search(text):
        if bound[1]:
            intent="must"
            notes.append("「"+bound[0]+"」表示不能不做，即必须做。中文‘不能做’和‘不能不做’方向相反，逐字核对两个否定。")
        else:
            intent="cannot"
            notes.append("肯定动词接「"+bound[0]+"」表示为情势所限不能做，先确认前一个动词是否也有否定。")
    elif (alt:=_ALTERNATIVE.search(text)) and not alt[2].startswith("も"):
        intent="alternative"
        notes.append("「"+alt[1]+"」是被排除的一方，真正选中或执行的是后面的「"+alt[2]+"」。不要调换两方。")
        if "先に" in text:
            notes.append("若在请人优先照顾另一方，原先一方让位或可以等，属自然意译。")
    elif "ないうちに" in text:
        intent="before"
        notes.append("ないうちに提示时间界限，指前一变化还没发生就做后面的事。用‘趁还保持原状’也成立，例如‘趁天还亮’与‘趁天还没黑’。")
    elif _FEASIBLE.search(text):
        intent="feasible"
        notes.append("外层否定排除了‘达不到’的程度，整体表示尚有可能办到。中文‘也行’‘可以’属于委婉肯定，不要求保留双重否定。")
    elif _CONDITION.search(text):
        intent="condition"
        notes.append("前件ないと表示若不做甲，后件说无法做到乙。‘得先做甲，否则做不到乙’和‘先做甲才能乙’均可。勿否定错前提。")
    elif "ずに済" in text or "ずにすむ" in text:
        intent="avoid"
        notes.append("ずに済む表示能避免前述动作。核对目标和结果，‘绕过’‘省去’‘免了’可以表达相同意思。")
    elif "ずに" in text and re.search(r"ても(?:いい|良い|大丈夫|構わない)",text):
        intent="allow"
        notes.append("允许不先做甲就做乙。允许保留原本状态也是正面表达，核对实际结果，无须用同样的否定句。")
    elif "たくない" in text and not _INDIRECT.search(text):
        intent="reluctant"
        notes.append("核对意愿指向。表达希望得到相反状态可以是自然意译，保留频度和语气即可。")
    elif _WHILE.search(text):
        intent="wait"
        notes.append("在条件满足之前留在原地。核对时间界限。‘待命’‘等候’等肯定说法也能表达禁止离开。")
    elif "秘密に" in text and re.search(r"(?:しよう|しとく|してお|してね|してくれ)",text):
        intent="secret"
        notes.append("核对谁跟谁保密。‘不外传’‘别告诉别人’也可表达保密，留心对谁保密。")
    elif _PARTIAL.search(text):
        intent="partial"
        notes.append("まだ与全部搭配后作部分否定，表达‘还没全…’。既不是‘完全没…’，也不是反问‘还不是全…了’。")
    elif _INDIRECT.search(text):
        intent="scope"
        notes.append("核对否定的范围。双重否定、保留态度和‘只能’都要读完整句，勿把委婉肯定改成绝对断言。")
    elif must:=_MUST.search(text):
        intent="must"
        notes.append("「"+must[0]+"」整体表示必须做。不能单取结尾理解为禁止。现译若已表达必须或得做，无需改措辞。")
    elif _OPTION.search(text):
        intent="optional"
        notes.append("核对免除义务或允许不做，区分‘不必做’与‘禁止做’。")
    elif _FORBID.search(text):
        intent="forbid"
        notes.append("结尾表示禁止，区分‘不许’与‘不必’。")
    elif _POLITE.search(text) and (text.endswith(("か","かな")) or re.search(r"[？?]",source)):
        intent="ask"
        notes.append("否定问式可能在请对方做前面的动作，核对请求方向与问句语气。")
    elif text.endswith("ませんか"):
        intent="invite"
        if "一緒に" in text or "てみませんか" in text:
            notes.append("这里在邀请对方参与。可用‘要不要…’或‘愿意…吗’。禁止和拒绝会颠倒意思。")
        else:
            notes.append("核对邀请、询问和否定陈述的区别，依语境判断。")
    elif _DECLINE.search(text):
        intent="decline"
        notes.append("核对‘はいいから’是否在婉拒或让对方不用准备。结合后一句去向判断，别把称呼当成动作主体。")
    elif _PREPARE.search(text):
        intent="prepare"
        notes.append("句末ておいて常在请对方提前做事。区分谁开口请求与谁实际执行。")
        if "教えておいて" in text:
            notes.append("这里是请听者事先告知或教会，不能误成说话人先去打听。对象不明时保留省略。")
    elif _RETURN.search(text):
        intent="return"
        notes.append("先に…戻っていて是请对方先回去。自然译成‘先回…’即可，无须补‘待着’或猜测等谁。")
    elif _WITHOUT.search(text):
        intent="without"
        notes.append("前一动作被否定，后一动作另看。不要把句中ないで一律当成劝阻。")
    elif DESTINATION.search(text):
        intent="destination"
        notes.append("地点后接まで和移动动词，核对到达地点及其后的动作。译成‘去了’或‘到了’都可表达此处的移动。")
    if sender:=_INCOMING.search(text):
        notes.append(f"「{sender[1]}」是から标出的来源，核对由谁发出、由谁接收。开头称呼指听者。注意别把来电人和接听人对调。")
    owner=_OWNER.search(text)
    actor=_ACTOR.search(text)
    if owner:
        notes.append("「"+owner[0]+"」修饰后面的名词，不能单凭它认定动作主体。若主语省略，保留说得通的人称。")
    if _CUSTODY.search(text):
        notes.append("「から預かる」表示从别人那里接手代管。这里保管人是我，委托人是から前面的那个人。不要跟預ける混淆。")
    if _LEARNER.search(text):
        notes.append("「に」标明学生是我。教的是我，另查施教者是谁、是谁的亲属。两个关系都要保留。")
    if re.search(r"(?:て|で)おいた",text):
        notes.append("动作已提前办妥。行动顺序一致时，因果连接和口语表达无需逐字对应。")
    if _RECEIVE.search(text) and re.search("から|に|は|が",text):
        notes.append("接收、借入或请人帮忙。てもらう的施惠者做前项动作，受益者接受帮助。")
        if "借り" in text:
            notes.append("从对方借来与对方借给我是同一方向。借りたまま表示借后仍未归还。")
    elif _GIVE.search(text) and (actor or owner or _PAIRED.search(text)) and intent not in ("stop","ask"):
        notes.append("区分替谁做和谁实际做。授受方向按谓词和助词核对，不能把受益人当成实施者。")
    if "帰りに" in text and re.search(r"分も|にも|私も|僕も",text):
        notes.append("帰りに是回程时。も表示‘也’，核对谁在回程中顺带为谁做事。")
    if _WAIT_RETURN.search(text):
        notes.append("帰る或戻る指回来或回去。まで表示等待的终点，待つ的动作持续到那个人返回。译文应明确‘等到某人回来’并保留地点。")
    elif re.search(r"(?:帰る|戻る)まで[^。！？]{0,18}待",text):
        notes.append("核对返回和等待的先后，注意句末否定和可能式。")
    if _PASSIVE.search(text):
        notes.append("区分被动、可能和敬语。被动句中受到影响的人和执行动作的人分开核对。")
        if parties:=_SENDER.match(text):
            notes.append("若属被动，「"+parties[1]+"」受影响，「"+parties[2]+"」做动作。中文也可由后者作主语，用主动句或‘得’字句，只看双方是否颠倒。")
    if _CAUSE.search(text):
        notes.append("若为使役句，区分让别人做事的人和实际做事的人。")
    if actor:
        if _FIRST.match(text,actor.start()):
            notes.append("「"+actor[1]+"」指说话者本人。若是主动句，核对是否被换成了听话人、亲属或旁人。")
        else:
            notes.append("核对「"+actor[1]+"」的话题或主格标记与其后谓词，留意被动、使役和呼语。")
    return Focus(intent,tuple(notes)) if notes else None


def _sense_unclear(row):
    if "先生" not in row["source"]:
        return False
    context=row["source"]+"".join(x["source"] for key in ("previous","following") for x in row.get(key,()))
    return not _MEDICAL.search(context) and not re.search(r"学校|生徒|教師|大学|塾|授業|教室|教え|担任",context)


def unsupported_subject(row,proposal):
    """A character's usual self-reference cannot fill in an unspoken subject."""
    if row.get("previous") or row.get("following"):
        return False
    src=row["source"]
    if re.search(r"[はがをに]|私|僕|俺|あたし|わたし|彼|君|自分|あなた|兄|姉|母|妹|弟|父|[ァ-ヺ]{2,}",src):
        return False
    old=row["translation"]
    a,b=_GUESS.match(old),_GUESS.match(proposal)
    return bool(a and b and a[1]!=b[1] and a[2]==b[2] and old[a.end():]==proposal[b.end():])


def _answer_to(row):
    previous=row.get("previous")
    if not previous and row.get("bridge"):
        previous=[row["bridge"]]
    if (previous and _YES.match(row["source"]) and not re.search(r"(?:でも|だけど|違う|ただし|じゃなく)",row["source"])
            and not _ACTOR.search(row["source"])
            and not re.search(r"[一-鿿ァ-ヺー]{1,8}(?:さん|ちゃん)?[がは]",row["source"])):
        question=previous[0]["source"]
        q=_VOICE_Q.search(question) or _ACTOR_Q.search(question)
        if q and q[1] not in ("私","僕","僕ら","私達","あなた","君","自分","誰","だれ"):
            return q[1]
    return ""


def for_row(row):
    # An explicit Aは品をBに渡した has its own two-party verifier.
    if sc._GIVE.fullmatch(row["source"]) and not row.get("name_hints"):
        return None
    reading=focus(row["source"])
    if _unspoken_person(row):
        reading=Focus("unspoken",("原文省略主语，缺少现场和人物依据，不推断性别。",))
    if who:=_answer_to(row):
        hint=f"这是对前句‘执行者是{who}吗’的肯定回答，核对省略的主语是否承接「{who}」。答话人不一定是执行者。"
        if re.search(r"(?:て|で)くれ",row["source"]):
            hint+=f"「{who}」为说话者做这件事。不要将前者当成受益人。"
        confirm=f"这是确认「{who}」做了前句的事，如中文明确填了其他执行者就要查证。保留前句的物品和动作。"
        reading=Focus(reading.intent if reading else "answer",(reading.cues if reading else ())+(hint,confirm))
    elif (row.get("previous") and _YES.match(row["source"]) and _HELPED.search(row["source"])
            and _HELPED.search(row["previous"][0]["source"])):
        hint="承接前句所说的帮助。核对前句用に标出的帮忙者，答话人得到帮助。请保留谁帮谁做事的语气，不要用括号补人称。"
        if re.search(r"(?:二人|ふたり|人たち|皆|みんな)に",row["previous"][0]["source"]):
            hint+="前句明确有多人帮忙，可译作‘他们帮我…’。"
        reading=Focus(reading.intent if reading else "help",(reading.cues if reading else ())+(hint,))
    if _sense_unclear(row):
        hint="先生是称呼，证据不足时无法确定具体职业，不应直接在医生和教师之间替换。"
        reading=Focus(reading.intent if reading else "address",(reading.cues if reading else ())+(hint,))
    if row.get("global_text") and _TELL.search(row["source"]):
        hint="共享词典没有前后文。只纠正明确的否定或动作错误。未点明的人称沿用现译，不要臆测另外的人。"
        reading=Focus(reading.intent if reading else "report",(reading.cues if reading else ())+(hint,))
    if reading and reading.intent=="cannot":
        reading=Focus(reading.intent,reading.cues+("情势所限而不能做。中文单独的‘得’加动词通常读 děi，表示有必要做。",))
    if reading and reading.intent=="alternative" and _EXCLUDED_SELF.search(row["source"]):
        reading=Focus(reading.intent,reading.cues+("说话人明确排除自己。中文应表达‘做这件事的是后者，不是我’。",))
    if fact:=row.get("continuity"):
        hint=f"原作明确「{fact['name']}」是「{fact['relation']}」。先确认本句的主语，再核对中文代词。不因姓名猜性别。"
        reading=Focus(reading.intent if reading else "identity",(reading.cues if reading else ())+(hint,))
    if not row.get("name_hints"):
        return reading
    hint="先核对日文姓名在现译中对应的原词。区分角色名和同形的副词。若把角色名译成了修饰动作的词，或换了人，改译用有其他台词佐证的中文译名。音译差异可待核。"
    return Focus(reading.intent if reading else "name",(reading.cues if reading else ())+(hint,))


def _unspoken_person(row):
    # Treat a guessed gender as unresolved only on a standalone, bare report.
    return (not row.get("previous") and not row.get("following") and not row.get("bridge")
            and re.match(r"^[「『“\s]*[他她](?!的|们|俩)",row.get("translation",""))
            and _UNNAMED_PAST.fullmatch(row["source"].rstrip(_END)))


def can_batch(row,reading):
    """A compact check is useful only when the salient cue has a counterpart.

    The model still reads both sentences and their own context. Never use
    this filter to decide a change or resolve a missing actor.
    """
    s,z=row["source"],row["translation"]
    if (row["kind"]!="message" or row["flags"] or row.get("ambiguous_voice")
            or row.get("role_terms") or row.get("forms") or row.get("participants")
            or row.get("continuity") or row.get("name_check") or row.get("after")
            or conflict(reading,z) or unresolved(row)):
        return False
    if (_INCOMING.search(s) or _RECEIVE.search(s) or _GIVE.search(s) or _CAUSE.search(s)
            or _answer_to(row) or _WAIT_RETURN.search(s) or _ALTERNATIVE.search(s)
            or _INDIRECT.search(s) or _CONDITION.search(s)):
        return False
    intent=reading.intent
    if row.get("name_hints"):
        return (intent=="name" and len(row["name_hints"])==1 and
                all(value and value in z for value in row["name_hints"].values()))
    if intent in ("stop","late","forbid","optional","must","invite","report"):
        if re.search(r"(?:ない|なかっ|ません|なくて|なけれ|ずに).+?(?:ない|なかっ|なくて|ません|ずに)",s):
            return False
        if intent=="optional":
            return bool(_UNNECESSARY.search(z) and not _REQUIRED.search(z))
        if intent=="must":
            return bool(_REQUIRED.search(z) or _REPEATED_NEG.search(z))
        if intent=="invite":
            return bool(re.search(r"吗|呢[？?]|要不要|愿不愿|是不是|有没有|吧[？?]?$",z))
        if intent=="report":
            return bool(re.search(r"没|未",z))
        return bool(_NOT_DO.search(z) and not _UNNECESSARY.search(z))
    if intent:
        return False
    # Katakana modifiers and passive descriptions can also be objects.
    # Keep transfers, personal possessives and compound roles separate.
    if re.search(r"彼|僕|俺|君|あなた|お前|兄|姉|妹|弟|父|母|先生|先輩|さん|ちゃん|くん|様",s):
        return False
    if _FIRST.search(s):
        return bool(re.search(r"我|咱",z) and not _PASSIVE.search(s))
    return not re.search(r"私|あたし|わたし|ぼく|[你您他她]",s+z) and not _ACTOR.search(s)


def retain_details(row):
    """An exchanged object's caption or an earlier question can fix the wording."""
    return bool(_CUSTODY.search(row["source"]) or _answer_to(row))


def draft_cues(row,reading):
    # Carry over a subject only for the draft. The independent judge receives
    # neither the old reading nor a label identifying the former translation.
    if (reading.intent=="cannot" and not _ACTOR.search(row["source"])
            and (subject:=re.match(r"^[「『“ ]*(我们|咱们|你们|您|我|你|他|她)(?!的)",row["translation"]))):
        return reading.cues+("原句主语省略，沿用「"+subject[1]+"」。",)
    return reading.cues


def mismatch(row,zh):
    """A concrete contradiction is a reason to re-read, never write evidence."""
    src=row["source"].rstrip(_END)
    if len(src)>700 or len(zh)>1200:
        return ""
    if _WAIT_RETURN.search(src) and (_AFTER_RETURN.search(zh) or
            (_DEPART.search(zh) and not re.search(r"回来|回去|回家|回到|返回|归来",zh))):
        return "等候应持续到当事人返回，不能把返回写成离开或从返回之后才开始等。"
    if ((call:=_INCOMING.search(src)) and "電話" in call[0]
            and re.search(r"(?:有人|有一?通|有个|有)[^，。！？]{0,6}(?:电话|来电)(?:是|要)?找",zh)):
        return "日文指出了打来电话的人，现译可能把来电人写成了接听人。"
    if _CONDITION.search(src) and (effect:=_NO_RESULT.search(zh)):
        if effect.start() and not _POLARITY_WORD.search(zh[:effect.start()]):
            return "日文说缺少前提才做不到后面的事，现译可能把前提翻成了肯定。"
    if ((bound:=_BOUND.search(src)) and not bound[1] and _REQUIRED.search(zh)
            and not re.search(r"不|没|无|未|别|休想|禁止|只得|难以",zh)):
        return "原句表达受情势限制不能做，请核对是否被译成必须做。"
    if (_EXCLUDED_SELF.search(src) and re.search(r"(?:是|由)我(?![的们])[^。，,！？]{0,16}[，,](?:而|并)?不(?:是|由)",zh)):
        return "日文排除了说话者本人，现译可能把执行者与被排除的人调换了。"
    if _LEARNER.search(src) and re.search(r"教(?:过|会|了|给)?(?:你|您)(?!的|们)",zh):
        return "日文中接受教导的是说话者本人，核对现译中的学生和老师。"
    if _CUSTODY.search(src) and re.search(r"我(?:委?托|让|请|交给)[^，。！？]{1,12}(?:保管|代管|照看|收着)",zh):
        return "说话人从对方那里接过物品保管，两人的保管关系可能译反了。"
    if (_answer_to(row) and re.search(r"(?:是我(?![的们])|由我|我亲自|我[^，。！？]{1,10}给(?!我))",zh)
            and not re.search(r"不是我|并非我|不是由我|不是我亲自",zh)):
        return "答话肯定了前句提到的执行者，请核对是否把动作错归给了答话人。"
    return ""


def unresolved(row):
    """A generic keep must not hide unresolved identity evidence."""
    if problem:=story_names.person_problem(row,row["translation"]):
        return problem
    if row.get("subject_variants"):
        return "同一日文句首出现几种不同写法，请对照位置核实人名与后面的动词。"
    if row.get("spelling_conflict"):
        return "本作有多种重复出现的译名，无法确定该沿用哪一个。请核对人物和场景。"
    if row.get("name_check"):
        choices=["「"+name+"」另有「"+zh+"」的译法" for name,zh in row["name_hints"].items()
                 if zh and zh not in row["translation"]]
        if choices:
            return "，".join(choices)+"。请核对这里指的是否为同一人。"
    src,zh=row["source"],row["translation"]
    if _unspoken_person(row):
        return "这句没有说出主语，也没有邻句能核对‘他’或‘她’，请结合场景确认。"
    if problem:=mismatch(row,zh):
        return problem
    if _PROFESSION.search(zh) and _sense_unclear(row):
        return "先生在这里的身份未明确，译作医生需要场景依据。"
    if _BOUND.search(src) and (reading:=focus(src)) and conflict(reading,zh):
        return "原句有连续否定，现译的行动要求可能恰好相反，请核对。"
    if (_FIRST.search(src) and not re.search(r"我|咱|本人|自己|我们",zh)
            and _RELATIVE_AS_ACTOR.search(zh) and not _PASSIVE.search(src) and not _CAUSE.search(src)):
        return "原文明确用了第一人称，现译可能把动作归给了其他人，请核对主语。"
    if ("教えておいて" in src and re.search(r"(?:问一|先问|打听|去问)",zh) and
            not re.search(r"(?:告[诉知]|转告|教|通知|说一声)",zh)):
        return "原句在请人告知或教会，现译却在询问，请核对动作方向。"
    return ""


def same_meaning(row,proposal,reading):
    """Veto only narrow, reversible differences. Never drop a named actor."""
    old=row["translation"]
    src=row["source"].rstrip(_END)
    if (not row.get("previous") and not row.get("following") and _OWNER.match(src)
            and not _ACTOR.search(src) and not re.search(r"[はが]|[「『」』\n]",src)
            and old.startswith("我") and old[1:]==proposal and not proposal.startswith(("的","们"))
            and re.match(r"(?:先|在|刚|才|又|听|看|读|得知|收到|拿到|见到)",proposal)):
        return "原句只说明所属，动作主体省略。现译补出第一人称可以成立。"
    if (reading.intent in ("stop","forbid") and ("ください" in src or "下さい" in src or reading.intent=="forbid")
            and _NOTICE.search(old) and _NOTICE.search(proposal)):
        def notice(s):
            return _NOTICE.sub("请勿",s).replace("请勿使用","请勿用")
        if notice(old)==notice(proposal):
            return "地点、对象与禁止的动作一致，保留现有的告示措辞。"
    if reading.intent=="return":
        m=re.fullmatch(r"((?:请|你|您|就|先){1,4}回[一-鿿]{1,10}?)(?:待着|呆着|等着)([吧呀啊哦。！？!？]*)",proposal)
        if m and "先" in m[1] and old==m[1]+m[2]:
            return "现译已表达先回去，等候的语气可省略。"
    if (reading.intent=="stop" and _NOT_DO.search(old) and old.count("松手")+proposal.count("松手")==1
            and old.replace("松开手","松手")==proposal.replace("松开手","松手")):
        return "请求的对象、动作和否定含义均未改变。"
    return ""


def variant_conflict(row,proposal):
    if _PARTIAL.search(row["source"]) and re.search(r"还不是(?:都|全|已经)",proposal):
        return "这里是部分否定，建议可能被读成肯定的反问，请核对完成程度。"
    if set(_PAREN_PERSON.findall(proposal))-set(_PAREN_PERSON.findall(row["translation"])):
        return "建议带有推测的人物占位，请对照场景确认。"
    if problem:=mismatch(row,proposal):
        return problem.replace("现译","改译")
    if (_sense_unclear(row) and (_PROFESSION.search(proposal) or _PROFESSION.search(row["translation"]))
            and bool(_PROFESSION.search(proposal))!=bool(_PROFESSION.search(row["translation"]))):
        return "先生所指的职业需要结合场景确认，保留现译。"
    if row.get("name_check") and any(alias and alias not in row["translation"] and alias not in proposal
                                     for alias in row["name_hints"].values()):
        return "建议未沿用其他句子中的译名，请先核实人物和用名。"
    return ""


def conflict(reading,text):
    """Do not present a proposal that has the wrong force as a confirmed edit."""
    if reading.intent=="late" and not re.search("晚|迟|早点|早些|尽早",text):
        return "请保留对时间早晚的叮嘱。"
    if reading.intent in ("stop","late"):
        if not _NOT_DO.search(text) or re.search(r"还不(?:快|赶)|怎么还不",text):
            return "改译没有明确保留劝阻的语气，请核对是否误成催促或状态描述。"
    if (reading.intent=="optional" and re.search(r"^(?:赶快|赶紧|快点|快些)[，,！! ]",text)
            and re.search(r"(?:不必|不用|别|不要|无需)(?:慌张|着急|急|赶)",text)):
        return "改译同时要求赶快和不必着急。请结合原句核对。"
    if reading.intent=="optional" and _PROHIBITED.search(text) and not _UNNECESSARY.search(text):
        return "原句允许不做，改译却禁止该动作。"
    if (reading.intent=="must" and _NEGATED_DUTY.search(text) and not _REPEATED_NEG.search(text)
            and not re.search(r"必须|一定要|务必|只好|只能|得[去做来走说]",text)):
        return "原句要求做某事，请核实改译是否把义务写成了禁止。"
    if reading.intent=="must" and _UNNECESSARY.search(text):
        return "原句有义务要求，改译却说可以不做。"
    if reading.intent=="cannot" and re.search(r"必须|不得不|非[^，。！？]{1,12}不可",text):
        return "原句表达不能这样做，请核实改译的方向。"
    if reading.intent=="forbid" and _UNNECESSARY.search(text) and not _PROHIBITED.search(text):
        return "原句有禁令，改译却说没有必要。"
    return ""

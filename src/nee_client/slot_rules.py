"""Scrollable beginner guide using the same artwork and registered paytable."""
from .language import tr
from PySide6.QtCore import Qt,QRectF,QPointF,QTimer
from PySide6.QtGui import QPainter,QColor,QPen,QFont,QPixmap
from PySide6.QtWidgets import QDialog,QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QLabel,QScrollArea,QDialogButtonBox,QFrame
from .slot_art import SlotArt
from .shared_assets import neeko_path
from .slot_contract import legacy,LINES
from .widgets import label

class Symbols(QWidget):
 def __init__(self,art,names,height=58):
    super().__init__();self.art=art;self.names=names;self.setMinimumHeight(height);self.setMinimumWidth(120);self.setMaximumHeight(height)
 def paintEvent(self,event):
    p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
    size=min(58,self.width()/max(1,len(self.names)));x=(self.width()-size*len(self.names))/2
    for i,name in enumerate(self.names):self.art.draw(p,name,QRectF(x+i*size,2,size,self.height()-4))

class DepositIllustration(QWidget):
 def __init__(self,root):
    super().__init__();self.setObjectName('rules-neeco-deposit-art');self.image=QPixmap(str(neeko_path(root,'neeko_007')));self.setFixedHeight(180)
 def paintEvent(self,event):
    p=QPainter(self);p.setRenderHint(QPainter.SmoothPixmapTransform)
    size=self.image.size().scaled(self.size(),Qt.KeepAspectRatio);p.drawPixmap((self.width()-size.width())//2,0,self.image.scaled(size,Qt.KeepAspectRatio,Qt.SmoothTransformation))

class LineExample(QWidget):
 def __init__(self,art,count):
    super().__init__();self.art=art;self.count=count;self.setMinimumSize(220,116);self.setMaximumHeight(116)
 def paintEvent(self,event):
    p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform);p.fillRect(self.rect(),QColor('#12213c'))
    w=min(280,self.width());x=(self.width()-w)/2
    for r in range(3):
        active=r in LINES[self.count-1];p.setPen(QPen(QColor('#f6ca69'),1));p.setBrush(QColor('#23d66c' if active else '#31415c'));p.drawEllipse(QPointF(x+13,21+r*36),6,6)
        for c in range(3):
            area=QRectF(x+30+c*(w-40)/3,5+r*36,(w-44)/3,32);p.fillRect(area,QColor('#fff0c6' if active else '#ccd1da'));self.art.draw(p,('seven','penguin','bell')[(r+c)%3],area.adjusted(10,1,-10,-1))

class Pair(QWidget):
 def __init__(self,left,right):
    super().__init__();self.flow=QBoxLayout(QBoxLayout.LeftToRight,self);self.flow.setContentsMargins(0,0,0,0);self.flow.addWidget(left,1);self.flow.addWidget(right,1)
 def resizeEvent(self,event):
    super().resizeEvent(event);vertical=self.width()<540;self.flow.setDirection(QBoxLayout.TopToBottom if vertical else QBoxLayout.LeftToRight)
    widths=[self.width()]*2 if vertical else [(self.width()-self.flow.spacing())//2]*2
    heights=[max(item.widget().minimumHeight(),item.widget().heightForWidth(width) if item.widget().hasHeightForWidth() else item.sizeHint().height()) for item,width in zip((self.flow.itemAt(0),self.flow.itemAt(1)),widths)]
    height=sum(heights)+self.flow.spacing() if vertical else max(heights)
    if self.minimumHeight()!=height:self.setMinimumHeight(height)

class GuideCard(QFrame):
 def __init__(self,*args,**kwargs):
    super().__init__(*args,**kwargs);self.fit_timer=QTimer(self);self.fit_timer.setSingleShot(True);self.fit_timer.timeout.connect(self.fit_text)
 def resizeEvent(self,event):super().resizeEvent(event);self.fit_timer.start(0)
 def fit_text(self):
    layout=self.layout();m=layout.contentsMargins();width=max(1,self.width()-m.left()-m.right());height=m.top()+m.bottom()+layout.spacing()*max(0,layout.count()-1)
    for i in range(layout.count()):
        item=layout.itemAt(i);widget=item.widget();height+=max(widget.minimumHeight(),widget.heightForWidth(width) if widget.hasHeightForWidth() else item.sizeHint().height())
    if self.minimumHeight()!=height:self.setMinimumHeight(height)

def text(value,size=13,color='#18345c'):
    w=label(value,size,color,wrap=True);w.setTextFormat(Qt.PlainText);return w

def heading(box,value):box.addWidget(text(value,19,'#11284a'))
def card(box,title,body,art=None,names=None,illustration=None):
    frame=GuideCard();frame.setStyleSheet('QFrame{background:#fff9e8;border:1px solid #ead399;border-radius:10px} QLabel{border:0;background:transparent}');inside=QVBoxLayout(frame);inside.setSpacing(6);inside.addWidget(text(title,15));inside.addWidget(text(body))
    if names:inside.addWidget(Symbols(art,names))
    if illustration:inside.addWidget(illustration)
    box.addWidget(frame)

def limits(page,contract):
    from .game_display import compact_amount
    snapshot=getattr(getattr(page,'worker',None),'last_snapshot',None) or {};p=snapshot.get('play') or {};rules=p.get('rules') or page.game;digits=page.canvas.decimals;scale=10**digits
    fmt=lambda value:compact_amount(str(value),digits)
    earned=int(rules.get('account_daily_reward_cap',2100*scale))
    spent=int(rules.get('account_daily_spend_cap',2100*scale))
    maximum=(p.get('nlsc_rules') or {}).get('max_seconds',rules.get('max_play_seconds',3600))
    duration=str(maximum//60)+tr('分') if maximum%60==0 else str(maximum)+tr('秒')
    return tr('1アカウントあたり・1日\n獲得できるNEECO：最大')+fmt(earned)+tr('\n使用できるNEECO：最大')+fmt(spent)+tr('\n\n1プレイ：')+duration+tr('まで\n預けられる合計：')+str(contract['limits']['deposit_neeco'])+tr(' NEECOまで（追加分を含む）\n1プレイの獲得上限：')+str(contract['limits']['reward_neeco'])+tr(' NEECO\n1プレイの使用上限：')+str(contract['limits']['spent_neeco'])+' NEECO'

class RulesDialog(QDialog):
 def __init__(self,owner,page):
    super().__init__(owner);self.setAttribute(Qt.WA_DeleteOnClose,True);self.setObjectName('slots-illustrated-rules');self.setWindowTitle(tr('NEE Slots — ゲームルール'));self.resize(840,720);self.setMinimumSize(330,380)
    self.contract=page.canvas.contract or legacy();r=self.contract['rules'];self.art=page.canvas.art
    outer=QVBoxLayout(self);self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setObjectName('slots-rules-scroll');outer.addWidget(self.scroll,1)
    content=QWidget();content.setObjectName('slots-rules-content');box=QVBoxLayout(content);box.setContentsMargins(18,16,18,20);box.setSpacing(15);self.scroll.setWidget(content)
    heading(box,tr('NEE Slots — はじめての遊び方'));box.addWidget(text(tr('にぃこと一緒に、横に並ぶ絵柄を楽しむスロットゲームです。')))
    card(box,tr('① ゲーム残高へNEECOを預ける'),tr('「デポジット」は、ウォレットのNEECOをゲーム用に預けることです。終了すると、使わなかった分と確定した当選分の残額がウォレットへ戻ります。'),illustration=DepositIllustration(page.root))
    card(box,tr('② ラインを選ぶ → ③ レバーを押す'),tr('1・2・3ラインから選び、右側の赤いレバーを押します。1ラインにつき1 NEECOを使います。リールは順番に自動で止まります。'))
    card(box,tr('④ 点灯している行の当たりを確認'),tr('点灯している横の行だけが配当の対象です。選んだラインは次の回転にも続きます。複数行が当たると配当は合計されます。'))
    heading(box,tr('点灯ラインと1回の使用量'))
    for count,description in ((1,tr('中央の1行')),(2,tr('中央と上の2行')),(3,tr('上・中央・下の3行'))):
        box.addWidget(Pair(LineExample(self.art,count),text(str(count)+tr('ライン：')+str(count)+' NEECO\n'+description+tr('が対象です。'),15)))
    heading(box,tr('当たりの絵柄'));box.addWidget(text(tr('表示は1ラインあたりの配当です。ボーナス中は')+str(r['bonus_multiplier'])+tr('倍になります。')))
    self.pay_labels=[]
    for row in self.contract['display']['paytable']:
        value=str(row['payout'])+' NEECO'+('\n＋ BONUS '+str(row['bonus'])+tr('回') if row['bonus'] else '')
        if row.get('adjacent'):value+=tr('\n2個は隣同士だけ')
        amount=text(value,17);amount.setObjectName('rules-pay-'+row['symbol']+'-'+str(row['count']));self.pay_labels.append(amount);box.addWidget(Pair(Symbols(self.art,[row['symbol']]*row['count']),amount))
    box.addWidget(text(tr('にぃこ2個は、左＋中央 または 中央＋右なら当たりです。3個揃った場合に2個の役を重ねて数えません。')))
    for names,caption in ((['niiko','niiko','bell'],tr('○ 左と中央が隣同士')),(['bell','niiko','niiko'],tr('○ 中央と右が隣同士')),(['niiko','bell','niiko'],tr('× 間が空いた2個は当たりません'))):box.addWidget(Pair(Symbols(self.art,names),text(caption,14)))
    if self.contract['display'].get('losing_symbols'):
        box.addWidget(Pair(Symbols(self.art,self.contract['display']['losing_symbols']),text(tr('ぶた・にわとり・うさぎ\n3個揃っても配当はありません。'),14)))
    heading(box,tr('ボーナスとチャンス'))
    card(box,tr('BONUS TIME — 配当')+str(r['bonus_multiplier'])+tr('倍'),tr('にぃこの役でボーナスに入ります。電光板の数字は残り回転数です。1回転ごとに1減り、再びにぃこの役が出ると回数が追加されます。最大')+str(r['bonus_cap'])+tr('回までです。'),self.art,['niiko','niiko','niiko'])
    card(box,tr('右のNeeTokenは絵柄に変身'),tr('左と中央が同じ「7以外」の絵柄で、右がNeeTokenなら、右のコインが同じ絵柄へ変わります。ハズレ絵柄に変わった場合は配当がありません。'),self.art,['bell','bell','coin'])
    card(box,tr('チェリー点灯 → 次の回転にチャンス'),(tr('左のリールのどこかにチェリーが止まると、次の1回転のチャンスが点灯します。当たりがなく、点灯ラインに同じ当たり絵柄が2個あれば、残りの1リールをもう一度回して3個揃えます。左右が同じで中央だけ違う場合も対象です。2個の組がないときや、ぶた・にわとり・うさぎでは回し直しません。権利は重ならず、再抽選は最大1リール・1回だけです。') if r.get('cherry_rescue')=='matching_pair_guaranteed' else tr('左のリールのどこかにチェリーが止まるとチャンスが点灯します。次の回転で当たりがなく、1コマずれると新しく揃う候補があれば、最大1リールを1回だけ再抽選します。権利は重ならず、必ず当たるわけではありません。配当は点灯ラインだけが対象です。')),self.art,['cherry'])
    heading(box,tr('遊べる量と時間'));self.limit_label=text(limits(page,self.contract),15);self.limit_label.setObjectName('rules-current-limits');box.addWidget(self.limit_label)
    box.addWidget(text(tr('1日の集計は日本時間です。ゲームを閉じて開き直しても、その日の獲得・使用量はリセットされません。預けた元本とその返却は、獲得・使用の成績に含まれません。')))
    box.addWidget(text(tr('当たり分を確保できる残り枠や資金が足りないときは、次の回転を止めます。配当を途中で切り捨てることはありません。')))
    heading(box,tr('やめるとき・困ったとき'))
    card(box,tr('払いだしてゲームを終了する'),tr('筐体画像の下の「ウォレットに払いだし、ゲームを終了する」ボタン、または「ゲームを閉じて戻る」メニューで終了します。残額の返却を確認します。「Thank you.」が表示されている間は精算を待ってください。使わなかったボーナス回数はNEECOに換算されません。'))
    card(box,tr('時間切れ・残高不足'),tr('残り10分未満になると時間表示が赤くなります。時間切れでは新しい回転を止め、残額を戻します。ゲーム残高が足りないときは、上限以内で追加デポジットするか、終了できます。'))
    card(box,tr('通信が途切れたとき'),tr('新しい回転を作り直さず「結果を確認」で同じ結果を確かめてください。確定済みの使用は取り消されません。アプリが落ちた場合も残額の記録は残り、利用権の失効後に返却が進みます。通信や検証処理が停止している間は返却確認待ちになります。'))
    box.addWidget(text(tr('ゲーム中は通常のウォレット操作・定期更新を停止します。ゲームに必要なNEECO通信は続きます。画面右下のスピーカーボタンでBGM・効果音をまとめてON/ミュートにできます。斜線つきはミュートです。音量は「サウンド」メニューで調整できます。')))
    self.version_label=text(tr('ゲーム版 ')+self.contract['version'],11,'#6c7d99');box.addWidget(self.version_label)
    buttons=QDialogButtonBox(QDialogButtonBox.Close);buttons.button(QDialogButtonBox.Close).setText(tr('閉じる'));buttons.rejected.connect(self.reject);outer.addWidget(buttons)

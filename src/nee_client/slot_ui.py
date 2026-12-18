"""Interactive gold/navy NEE Slots machine; all results come from verified Core state."""
from .language import tr
import math,random,time
from decimal import Decimal,InvalidOperation
from PySide6.QtCore import Qt,QRectF,QPointF,QTimer,Signal
from PySide6.QtGui import QPainter,QColor,QPen,QFont,QLinearGradient,QRadialGradient,QPainterPath,QPixmap
from PySide6.QtWidgets import QWidget,QVBoxLayout,QScrollArea,QPushButton,QDialog,QLineEdit,QHBoxLayout,QLabel,QDialogButtonBox,QMessageBox,QStackedWidget,QSizePolicy
from nee_core.slots import LINES
from .slot_contract import SYMBOLS,legacy
from .slot_timing import stages
from . import model
from .shared_assets import neeko_path,SLOT_EXPRESSIONS
from .widgets import label,MUTED

GOLD=QColor('#f2bc43');NAVY=QColor('#101c3b')
MESSAGES={'GAME_ADMIN_SPEND_LIMIT':'管理者の1回の使用上限とゲーム設定が一致していません。管理者へご連絡ください。','GAME_ADMIN_REWARD_LIMIT':'管理者の1回の報酬上限とゲーム設定が一致していません。管理者へご連絡ください。','SLOT_TEST_ONLY':'このネットワークではゲームを開始できません。','GAME_MODULE_NOT_REGISTERED':'ゲームの更新を確認しています。しばらくしてから開き直してください。','GAME_PRESENTATION_UNSUPPORTED':'このゲームの表示にはクライアントの更新が必要です。','GAME_MODULE_HASH':'ゲームの版を確認できません。接続を確認してください。','NLSC_RATE_LIMIT':'前の回転の確認が終わるまで少しお待ちください。','NLSC_MAINTENANCE':'メンテナンス中です。残額の返却を確認します。','NLSC_PENDING':'結果を確認しています。もう一度回さずにお待ちください。','NLSC_NOT_CONFIGURED':'このゲームのNLサイドチェーンは未登録です。','GAME_PREVIOUS_SETTLING':'前のゲーム残高の精算を待っています。しばらくしてから再度開いてください。','OLD_SLOT_PENDING':'以前のゲーム要求を確認しています。期限と精算を確認してから再度開いてください。','SLOT_DEPOSIT_REQUIRED':'先にデポジットしてね！','INSUFFICIENT_BALANCE':'ウォレットのNEECOが足りないようです。','SLOT_DEPOSIT_LIMIT':'1回の起動で預けられる合計は2,100 NEECOまでです。','SLOT_REWARD_BUDGET_LOW':'獲得できる残り枠が少なくなりました。残額を戻せます。','ACCOUNT_DAILY_SPEND_LIMIT':'使用できる枠の上限に達しました。残額を戻しましょう。','SLOT_BANK_FUNDS_LOW':'ゲームの報酬資金を確認しています。残額は戻せます。','APP_DISABLED':'このゲームは現在停止されています。残額を戻しましょう。','SLOT_PENDING':'回転の結果を確認しています。新しく回さずにお待ちください。','PLAY_EXPIRED':'時間になりました。残額を戻します。','APP_SESSION_EXPIRED':'接続の期限になりました。残額の返却を確認します。','SLOT_REQUEST_EXPIRED_UNUSED':'要求が確定せず期限が切れました。資金は消費されていません。'}

class SlotCanvas(QWidget):
 def __init__(self,page):
  super().__init__();self.page=page;self.setMinimumSize(900,600);self.setObjectName('nee-slots-machine');self.setMouseTracking(True)
  self.lines=1;self.bonus=0;self.cherry=False;self.wallet=None;self.credit=None;self.decimals=2;self.ready=False;self.busy=False;self.pending=False
  self.grid=[['seven','penguin','bell'],['niiko','watermelon','seven'],['cherry','bell','coin']]
  self.actor='normal';self.comment='';self.comment_until=0;self.next_comment=random.randint(8,12)
  self.server_at=0;self.server_time=0;self.deadline=0;self.phase=0;self.spinning=False;self.animation_start=0;self.final=None;self.last_result_id=None;self.win_flash_until=0;self.bonus_intro_until=0;self.seen_first=False;self.expect_spin=False;self.timed_out=False
  self.images={name:QPixmap(str(neeko_path(page.root,ident))) for name,ident in SLOT_EXPRESSIONS.items()}
  from .slot_art import SlotArt
  self.art=SlotArt(page.root);self.coin=self.art.coin;self.symbol_sheet=self.art.sheet;self.header=QPixmap(str(page.root/'assets/art/games/slots-header.png'));self.cabinet=QPixmap(str(page.root/'assets/art/games/slots-cabinet-077.png'))
  self.contract=legacy();self.reel_symbols=self.contract['display']['symbols']
  self.lever_start=None;self.cooldown_until=0;self.verified_credit=None;self.flip_rows={};self.has_play=False;self.availability={};self.animation_cues=set()
  self.buttons=[]
  for n,x in [(1,644),(2,805),(3,975)]:
   button=QPushButton(str(n)+tr('ライン'),self);button.setObjectName('slot-lines-'+str(n));button.setCheckable(True);button.setAutoDefault(False);button.setDefault(False);button.clicked.connect(lambda _,v=n:self.choose(v));self.buttons.append((button,QRectF(x,685,145,61)))
  self.deposit=QPushButton(tr('デポジット'),self);self.deposit.setObjectName('slot-deposit');self.deposit.clicked.connect(page.deposit);self.buttons.append((self.deposit,QRectF(1100,867,245,60)))
  self.return_button=page.return_button
  self.check=QPushButton(tr('結果を確認'),self);self.check.clicked.connect(lambda:page.command('check'));self.check.setObjectName('slot-check');self.buttons.append((self.check,QRectF(1145,771,220,36)))
  self.lever=QPushButton('',self);self.lever.setObjectName('slot-lever');self.lever.setToolTip(tr('レバーを引いて回す'));self.lever.setAccessibleName(tr('スロットを回す'));self.lever.setStyleSheet('QPushButton{background:transparent;border:0}QPushButton:focus{border:2px solid #ffd968;border-radius:12px}');self.lever.clicked.connect(self.spin);self.buttons.append((self.lever,QRectF(1370,155,145,445)))
  self.timer=QTimer(self);self.timer.setInterval(150);self.timer.timeout.connect(self.tick);self.timer.start();self.sync()
 def choose(self,n):
  if self.busy or self.spinning:return
  self.lines=n;self.page.sound.se('line_'+str(n));self.sync();self.update()
 def spin(self):
  if not self.ready or self.busy or self.spinning or time.monotonic()<self.cooldown_until:return
  if self.credit is None or self.credit<self.lines*10**self.decimals:
   self.speak('normal',tr('先にデポジットしてね！') if self.credit==0 else tr('ゲーム残高が足りません。追加でデポジットしてね！'));self.page.sound.se('ng');self.deposit.setFocus();return
  self.expect_spin=True;self.spinning=True;self.busy=True;self.animation_start=0;self.lever_start=time.monotonic();self.credit-=self.lines*10**self.decimals;self.final=None;self.timer.setInterval(45)
  self.page.sound.se('lever');self.sync();self.page.command('spin',self.lines)
 def speak(self,actor,text,seconds=5):self.actor=actor;self.comment=text;self.comment_until=time.monotonic()+seconds if seconds else 0;self.update()
 def sync(self):
  available=self.ready and not self.busy and not self.spinning and not self.pending
  can_spin=available and time.monotonic()>=self.cooldown_until
  key=(available,can_spin,self.has_play,self.lines,self.credit==0,self.pending,self.busy,self.page.closing_game,self.availability.get('start_allowed',True))
  if getattr(self,'_control_state',None)==key:return
  self._control_state=key
  for button,_ in self.buttons:
   if button in (self.lever,self.deposit,self.return_button):button.setEnabled(available)
  for n in (1,2,3):
   button=self.buttons[n-1][0];button.setChecked(n==self.lines);button.setEnabled(available)
  self.lever.setEnabled(can_spin);self.deposit.setEnabled(available and (self.has_play or self.availability.get('start_allowed',True)))
  self.return_button.setEnabled(not self.page.closing_game)
  self.check.setVisible(self.pending);self.check.setEnabled(not self.busy)
  for button,_ in self.buttons:
   if button is self.lever:continue
   chosen=button.isCheckable() and button.isChecked();highlight=button is self.deposit and self.credit==0
   if button.isCheckable():
    button.setStyleSheet('QPushButton{color:#14213b;font-weight:bold;background:transparent;border:0;outline:0;border-radius:20px}QPushButton:checked{color:#07152e;background:rgba(255,233,103,65)}QPushButton:disabled{color:#8d7f64;background:rgba(15,25,45,90)}QPushButton:focus{border:0;outline:0;text-decoration:underline}')
    continue
   button.setStyleSheet('QPushButton{color:#10213d;font-weight:bold;border:3px solid #f3c361;border-radius:13px;padding:4px;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #fff4cc,stop:.45 '+('#ffe477' if chosen or highlight else '#f2e2b4')+',stop:1 '+('#e8a318' if chosen or highlight else '#dbc999')+')}QPushButton:disabled{color:#8290a4;border-color:#82734d;background:#37405a}QPushButton:focus{border:3px solid white}')
 def pause_unconfirmed(self):
  if self.spinning and not self.final:
   self.spinning=False;self.expect_spin=True;self.pending=True;self.busy=False;self.flip_rows={};self.timer.setInterval(150)
   self.speak('anxious',tr('回転結果を確認中です。新しい回転は行いません。'),0)
   self.sync();self.update()
 def update_value(self,value):
  state=value.get('state')
  if state=='working':self.busy=True;self.sync();return
  if state in ('action_error','error'):
   self.busy=False;self.pending=value.get('pending',False)
   if self.pending:self.pause_unconfirmed()
   if not self.pending and not self.final:
    self.spinning=False;self.expect_spin=False;self.final=None;self.flip_rows={};self.credit=self.verified_credit;self.timer.setInterval(150)
   message=tr('1回の起動で預けられる合計は')+str(self.contract['limits']['deposit_neeco'])+tr(' NEECOまでです。') if value.get('code')=='SLOT_DEPOSIT_LIMIT' else tr(MESSAGES.get(value.get('code'),tr('接続・結果を確認してください。 ')+str(value.get('code',''))))
   self.speak('anxious',message,0 if self.pending else 8);self.page.sound.se('ng');self.sync();return
  if state!='active' or 'slots' not in value:return
  data=value['slots'];p=data.get('play') or {};lease=value.get('lease') or {};old_credit=self.credit
  self.has_play=p.get('status') in ('SLOT_ACTIVE','NLSC_LOCKED');self.availability=data.get('availability',{})
  if data.get('contract'):self.contract=data['contract'];self.reel_symbols=self.contract['display']['symbols']
  self.ready=bool(data.get('renderable',True) and lease and data['registered'] and data['enabled'] and data['configured'] and not p.get('closed'))
  self.decimals=data['decimals'];self.wallet=int(data['wallet_balance']);self.verified_credit=int(p.get('held','0')) if self.has_play else 0
  self.server_at=time.monotonic();self.server_time=data['timestamp'];self.deadline=lease.get('deadline',0);self.pending=self.page.worker.journal().exists() if self.page.worker else False
  result=p.get('last_result');ident=(result or {}).get('request_id');current=(self.final or {}).get('request_id')
  recover=bool(value.get('animate_result'))
  if ident and ident!=self.last_result_id and (self.expect_spin or recover) and ident!=current:
   self.final=result;self.final_play=dict(p);self.animation_cues=set();self.animation_start=time.monotonic();self.spinning=True;self.busy=True;self.expect_spin=True;self.timer.setInterval(45)
   if recover and old_credit is None:self.credit=max(0,self.verified_credit-int(result['payout']))
   before=result.get('proof',{}).get('body',{}).get('timestamp',data['timestamp']);wait=6 if result.get('respun_reel') is not None and result.get('wild_rows') else 5 if result.get('respun_reel') is not None or result.get('wild_rows') else 4
   wait=p.get('game_state',{}).get('interval',wait)
   self.cooldown_until=max(self.cooldown_until,time.monotonic()+max(0,before+wait-data['timestamp']))
  elif not self.spinning:
   self.credit=self.verified_credit;self.busy=False;self.bonus=p.get('bonus_remaining',0);self.cherry=p.get('cherry',False)
   if result:self.grid=[list(row) for row in result['grid']];self.last_result_id=ident
   self.page.sound.bgm('bonus' if self.bonus else 'normal')
  if not self.spinning:
   if self.credit==0:self.speak('normal',tr('先にデポジットしてね！'),0)
   elif old_credit in (None,0) or self.comment.startswith(tr('先にデポジット')):self.speak('normal',tr('よーし、まわしましょう！'),4)
  self.seen_first=True
  self.page.footer.setText('Nee Light Chain ● Online / '+str(data['height'])+tr(' ブロック高 / ウォレット ')+model.format_amount(data['wallet_balance'],self.decimals)+' NEECO')
  self.sync();self.update()
 def finish_spin(self):
  self.result_cues(float('inf'))
  r=self.final;p=self.final_play;self.grid=[list(row) for row in r['grid']];self.last_result_id=r['request_id'];self.bonus=r['bonus_remaining'];self.cherry=r['cherry'];self.credit=int(p['held']);self.verified_credit=self.credit
  self.spinning=False;self.busy=False;self.expect_spin=False;self.final=None;self.flip_rows={};self.timer.setInterval(150)
  self.win_flash_until=time.monotonic()+3 if r['wins'] else 0
  if any(x['symbol'] in ('niiko','niiko2') for x in r['wins']):self.bonus_intro_until=time.monotonic()+4.5
  symbols={x['symbol'] for x in r['wins']};actor='normal';text=tr('よーし、まわしましょう！')
  if 'seven' in symbols:actor='surprised';text=tr('すごいっ！');self.page.sound.se('win_777')
  elif symbols&{'niiko','niiko2'}:actor='happy';text=tr('ボーナスです！');self.page.sound.se('win_bonus')
  elif r['wins']:actor='cheer';text=tr('当たりぃ！');self.page.sound.se('win_small')
  elif self.cherry:actor='expectant';text=tr('これはきますね！')
  elif p.get('misses',0)>=5:actor='anxious';text=tr('ひぇ～、のまれるぅ。')
  self.actor=actor;self.comment='';self.comment_until=0;self.next_comment-=1
  if self.credit==0:self.speak('normal',tr('先にデポジットしてね！'),0)
  elif self.next_comment<=0:self.speak(actor,text);self.next_comment=random.randint(8,12)
  self.page.acknowledge_result(r['request_id']);self.page.sound.bgm('bonus' if self.bonus else 'normal');self.page.sound.se('line_'+str(self.lines));self.sync();self.update()
 def tick(self):
  self.phase+=1
  if self.comment_until and time.monotonic()>self.comment_until:self.comment='';self.comment_until=0
  if self.spinning and not self.final and self.lever_start is not None and time.monotonic()-self.lever_start>=8:self.pause_unconfirmed()
  if self.spinning:
   if self.final:
    elapsed=time.monotonic()-self.animation_start;t=stages(self.final);initial=self.final.get('initial_grid',self.final['raw_grid']);raw=self.final['raw_grid'];respun=self.final.get('respun_reel');wild=self.final.get('wild_rows',[])
    self.flip_rows={}
    for col in range(3):
     for row in range(3):
      if elapsed<t['stops'][col]:self.grid[row][col]=random.choice(self.reel_symbols)
      elif respun is not None and t['respin_start']<=elapsed<t['respin_end'] and col==respun:self.grid[row][col]=random.choice(self.reel_symbols)
      else:self.grid[row][col]=(raw if elapsed>=t['respin_end'] else initial)[row][col]
    if elapsed>=t['respin_end']+.1:
     progress=min(1,max(0,(elapsed-t['respin_end']-.1)/.55))
     for row in wild:
      self.grid[row][2]=raw[row][2] if progress<.5 else self.final['grid'][row][2];self.flip_rows[row]=progress
    self.result_cues(elapsed)
    if elapsed>=t['finish']:self.finish_spin()
   else:
    for row in range(3):
     for col in range(3):self.grid[row][col]=random.choice(self.reel_symbols)
  if self.deadline and self.remaining()<=0 and not self.timed_out:self.timed_out=True;QTimer.singleShot(0,self.page.owner.end_game)
  self.sync();self.update()
 def result_cues(self,elapsed):
  if not self.final:return
  t=stages(self.final);raw=self.final['raw_grid'];respun=self.final.get('respun_reel')
  # The left reel may change again in a rescue, so announce its final stop.
  cherry_at=t['respin_end'] if respun==0 else t['stops'][0]
  if elapsed>=cherry_at and self.final.get('cherry') and any(row[0]=='cherry' for row in raw) and 'cherry' not in self.animation_cues:
   self.animation_cues.add('cherry');self.page.sound.se('cherry')
  if elapsed>=t['respin_end']+.1 and self.final.get('wild_rows') and 'coin_change' not in self.animation_cues:
   self.animation_cues.add('coin_change');self.page.sound.se('coin_change')
 def remaining(self):return max(0,self.deadline-self.server_time-(time.monotonic()-self.server_at)) if self.deadline else 3600
 def lever_offset(self):
  if self.lever_start is None:return 0
  return 65*math.sin(min(1,max(0,(time.monotonic()-self.lever_start)/.4))*math.pi)
 def resizeEvent(self,event):
  super().resizeEvent(event);s=min(self.width()/1536,self.height()/1024);self.scale=s;self.ox=(self.width()-1536*s)/2;self.oy=(self.height()-1024*s)/2
  for button,r in self.buttons:button.setGeometry(int(self.ox+r.x()*s),int(self.oy+r.y()*s),int(r.width()*s),int(r.height()*s));button.setFont(QFont('sans-serif',max(9,int(19*s))))
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.SmoothPixmapTransform);p.fillRect(self.rect(),NAVY)
  s=min(self.width()/1536,self.height()/1024);p.translate((self.width()-1536*s)/2,(self.height()-1024*s)/2);p.scale(s,s)
  # Raster cabinet supplies sculpted metal, glass, chrome and control sockets;
  # every number, result, lamp and character below remains live game state.
  p.drawPixmap(QRectF(0,0,1536,1024).toRect(),self.cabinet)
  logo=QPainterPath();logo.addText(0,0,QFont('sans-serif',52,QFont.Bold,True),'NEE Slots');bounds=logo.boundingRect();p.save();p.translate(87,92);p.scale(385/bounds.width(),58/bounds.height());p.setPen(QPen(QColor('#583410'),7,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin));p.setBrush(QColor('#122445'));p.drawPath(logo);p.setPen(QPen(QColor('#ffe597'),3,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin));p.drawPath(logo);p.restore()
  remaining=self.remaining();minutes=math.ceil(remaining/60)
  self.text(p,QRectF(1270,35,215,55),tr('残り')+str(minutes)+tr('分'),27,'#ff8076' if remaining<600 else '#efffdf',True)
  self.text(p,QRectF(65,197,348,45),tr('役一覧'),29,'#10203d',True)
  y=248
  for i,item in enumerate(self.contract['display']['paytable']):
   height=42 if item['bonus'] else 37
   p.fillRect(QRectF(73,y,330,height-1),QColor(255,248,217,95 if i%2==0 else 0))
   for j in range(item['count']):self.symbol(p,item['symbol'],QRectF(78+j*46,y+1,43,37))
   if item['bonus']:
    self.text(p,QRectF(220,y,178,23),str(item['payout'])+' NEECO',17,'#0c1c38',True)
    self.text(p,QRectF(220,y+23,178,21),'+ BONUS '+str(item['bonus'])+tr('回'),13,'#74500d',True)
   else:self.text(p,QRectF(226,y,170,height),str(item['payout']),26,'#0c1c38',True)
   y+=height
  self.text(p,QRectF(75,482,320,20),tr('1ラインあたり・ボーナス中は')+str(self.contract['rules']['bonus_multiplier'])+tr('倍'),12,'#263650')
  self.text(p,QRectF(75,503,320,18),tr('にぃこ2個は隣同士のみ'),12,'#263650')
  image=self.images.get(self.actor,self.images['normal'])
  target=QRectF(0,580,350,350);size=image.size().scaled(target.size().toSize(),Qt.KeepAspectRatio)
  p.drawPixmap(QRectF(target.x()+(target.width()-size.width())/2,target.y(),size.width(),size.height()).toRect(),image)
  if self.comment:
   bubble=QRectF(282,610,151,119);p.setBrush(QColor('#fff9e9'));p.setPen(QPen(GOLD,3));p.drawRoundedRect(bubble,23,23);self.text(p,bubble.adjusted(9,8,-9,-8),self.comment,15,'#14213c',True,wrap=True)
  now=time.monotonic();intro=now<self.bonus_intro_until;winning=now<self.win_flash_until
  if self.bonus or intro:
   glow=QRadialGradient(QPointF(917,152),480);glow.setColorAt(0,QColor(255,151,25,90+30*(self.phase%3)));glow.setColorAt(1,QColor(255,120,10,0));p.fillRect(QRectF(500,110,820,90),glow)
  self.text(p,QRectF(555,120,550,58),('BONUS START!' if intro and self.phase%4<2 else 'BONUS TIME '+str(self.bonus).zfill(2)),37,'#ffe56b' if self.bonus or intro else '#927d51',True)
  self.text(p,QRectF(1100,124,165,53),'WIN ×'+str(self.contract['rules']['bonus_multiplier']) if self.bonus else 'NEET',25,'#ffdb75',True)
  # Slow marquee chase in bonus; short distinct white/gold fanfare burst.
  for i in range(23):
   active=(i+self.phase)%5<2
   color=QColor('#fffbe0' if active else '#ffa231') if winning or intro else QColor('#ffe49a' if active else '#a87a32') if self.bonus else QColor('#cbb17b')
   for y in (105,192):
    x=555+i*32
    if self.bonus or winning or intro:
     halo=QRadialGradient(QPointF(x,y),17);halo.setColorAt(0,QColor(color.red(),color.green(),color.blue(),150));halo.setColorAt(1,QColor(255,180,0,0));p.setPen(Qt.NoPen);p.setBrush(halo);p.drawEllipse(QPointF(x,y),17,17)
    p.setBrush(color);p.setPen(QPen(QColor('#a87323'),1));p.drawEllipse(QPointF(x,y),5.5,5.5)
  if self.bonus or intro or winning:
   for i,(x,y) in enumerate(((620,70),(720,42),(824,29),(930,29),(1038,42),(1138,70))):
    hue=('#62dcff','#ffd65f','#ff8fbd')[(i+self.phase//2)%3];c=QColor(hue);halo=QRadialGradient(QPointF(x,y),34);halo.setColorAt(0,QColor(c.red(),c.green(),c.blue(),180));halo.setColorAt(1,QColor(c.red(),c.green(),c.blue(),0));p.setPen(Qt.NoPen);p.setBrush(halo);p.drawEllipse(QPointF(x,y),34,24)
  # Keep the artwork's curved glass and vertical dividers visible.
  for row in range(3):
   for col in range(3):
    r=QRectF(526+col*249,253+row*116,231,113)
    if row<2:p.setPen(QPen(QColor(164,116,45,120),1));p.drawLine(r.bottomLeft(),r.bottomRight())
    icon=r.adjusted(37,6,-37,-6)
    if col==2 and row in self.flip_rows:
     width=icon.width()*abs(math.cos(math.pi*self.flip_rows[row]));icon=QRectF(icon.center().x()-width/2,icon.y(),width,icon.height())
    if icon.width()>1:self.symbol(p,self.grid[row][col],icon)
   y=307+row*121;enabled=row in LINES[self.lines]
   for x in (490,1296):
    p.setPen(QPen(QColor('#fff0a5'),2));p.setBrush(QColor('#25ef67' if enabled else '#263c39'));p.drawEllipse(QPointF(x,y),11,11)
   self.text(p,QRectF(451,y-39,41,23),[tr('上'),tr('中'),tr('下')][row],15,'#ffe298',True)
  self.text(p,QRectF(451,690,163,51),'● CHERRY',21,'#ff5c53' if self.cherry and self.phase%4 else '#715057',True)
  self.text(p,QRectF(1140,691,257,46),'BET '+str(self.lines)+' NEECO',26,'#ffe075',True)
  self.text(p,QRectF(227,852,390,28),tr('ゲーム残高'),21,'#fff4d3',True);self.text(p,QRectF(220,889,410,44),self.quantity(self.credit)+' NEECO',30,'#ffdc67',True)
  self.text(p,QRectF(658,854,305,27),tr('ウォレット残高'),18,'#e8cd84',True);self.text(p,QRectF(655,894,315,34),self.quantity(self.wallet)+' NEECO',24,'#ffedbd',True)
  # One independent pull/return animation, with a fixed mechanical socket.
  offset=self.lever_offset();base=QPointF(1415,477);tip=QPointF(1453,229+offset)
  for width,color in ((30,'#54391b'),(26,'#ffc866'),(18,'#f9f5d6'),(10,'#8c7d65'),(4,'#fff9d8')):
   p.setPen(QPen(QColor(color),width,Qt.SolidLine,Qt.RoundCap));p.drawLine(base,tip)
  g=QRadialGradient(QPointF(tip.x()-14,tip.y()-18),72);g.setColorAt(0,QColor('#fff1dc'));g.setColorAt(.18,QColor('#ff6753'));g.setColorAt(.42,QColor('#ed1830'));g.setColorAt(.82,QColor('#81061b'));g.setColorAt(1,QColor('#2d0915'));p.setBrush(g);p.setPen(QPen(QColor('#ffdb90'),3));p.drawEllipse(tip,49,49)
  if not self.ready:self.text(p,QRectF(510,772,620,30),tr('接続・登録・残高を確認しています…') if not self.busy else tr('確定を確認しています…'),17,'#f0d386')
 def quantity(self,value):return '—' if value is None else model.format_amount(str(value),self.decimals)
 @staticmethod
 def text(p,r,text,size,color,bold=False,italic=False,wrap=False):
  font=QFont('sans-serif',size,QFont.Bold if bold else QFont.Normal,italic)
  if wrap:
   from PySide6.QtGui import QFontMetricsF
   while font.pointSizeF()>9:
    bounds=QFontMetricsF(font).boundingRect(r,int(Qt.TextWordWrap),text)
    if bounds.width()<=r.width() and bounds.height()<=r.height():break
    font.setPointSizeF(font.pointSizeF()-.5)
  if not wrap:
   from PySide6.QtGui import QFontMetricsF
   metrics=QFontMetricsF(font);ratio=min(1,r.width()/max(1,metrics.horizontalAdvance(text)),r.height()/max(1,metrics.height()));font.setPointSizeF(max(1,font.pointSizeF()*ratio))
  p.setFont(font);p.setPen(QColor(color));p.drawText(r,int(Qt.AlignCenter|(Qt.TextWordWrap if wrap else Qt.TextSingleLine)),text)
 @staticmethod
 def panel(p,r,navy=False):
  gold=QLinearGradient(r.topLeft(),r.bottomLeft())
  for at,c in [(0,'#fff6c9'),(.12,'#ffc829'),(.3,'#ad6411'),(.48,'#ffe99c'),(.75,'#d58b12'),(1,'#fff0a9')]:gold.setColorAt(at,QColor(c))
  p.setBrush(gold);p.setPen(QPen(QColor('#ffe2a0'),2));p.drawRoundedRect(r,23,23);p.setBrush(QColor('#111e39' if navy else '#f2d999'));p.setPen(QPen(QColor('#784619'),2));p.drawRoundedRect(r.adjusted(8,8,-8,-8),17,17)
 def symbol(self,p,name,r):self.art.draw(p,name,r)

class SlotPage(QWidget):
 def __init__(self,owner,game):
  super().__init__();self.owner=owner;self.game=game;self.root=owner.root;self.worker=None;self.closing_game=False
  from .slot_sound import GameSound
  self.sound=GameSound(self.root,owner.controller.settings.get('sound',{}),self)
  self.return_button=QPushButton(tr('ウォレットに払いだし、ゲームを終了する'),self);self.return_button.setObjectName('slot-return');self.return_button.setMinimumHeight(46);self.return_button.setAutoDefault(False);self.return_button.clicked.connect(self.cashout)
  self.return_button.setStyleSheet('QPushButton{background:#f9d85b;color:#10213d;font-size:14px;font-weight:bold;border:2px solid #d39a22;border-radius:8px;padding:8px}QPushButton:focus{border-color:#173958;text-decoration:underline}QPushButton:disabled{background:#d7dce4;color:#7c8594}')
  from .slot_controls import SoundButton,BottomControls
  self.sound_button=SoundButton(self);self.sound_button.toggled.connect(self.set_sound_enabled);self.sound.changed.connect(self.sound_button.sync);self.sound_button.sync(self.sound.enabled,self.sound.volume)
  self.bottom_controls=BottomControls(self.return_button,self.sound_button,self)
  box=QVBoxLayout(self);box.setContentsMargins(0,0,0,0);self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.canvas=SlotCanvas(self);self.sound.status.connect(lambda text:self.canvas.speak('anxious',text,8));self.scroll.setWidget(self.canvas);self.stack=QStackedWidget();self.stack.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding);self.stack.addWidget(self.scroll)
  from .game_wait import GameWait
  self.wait=GameWait(self.root,self.back_from_wait,self.retry_return,self);self.stack.addWidget(self.wait);self.stack.setCurrentWidget(self.wait);box.addWidget(self.stack,1);box.addWidget(self.bottom_controls);self.bottom_controls.hide()
  self.footer=label(tr('Nee Light Chain ○ 確認中 / — ブロック高'),12,MUTED,wrap=True,name='game-network-footer');self.footer.setStyleSheet('background:#101c3b;color:#d8e9db;padding:7px;');box.addWidget(self.footer)
 def set_sound_enabled(self,on):
  from .slot_menu import set_enabled
  set_enabled(self.owner,self,on)
 def update_state(self,value):
  state=value.get('state')
  if state in ('connecting','closing','closed','return_pending','error'):self.bottom_controls.hide()
  elif state=='active':self.bottom_controls.setVisible(not self.closing_game and value.get('slots',{}).get('renderable',True))
  if state=='active' and not value.get('slots',{}).get('renderable',True):self.stack.setCurrentWidget(self.wait);self.wait.show_state('error',tr('このゲームの表示にはクライアントの更新が必要です。残額の返却を確認しています。'));return
  if state=='active' and not self.closing_game:self.stack.setCurrentWidget(self.scroll);self.canvas.update_value(value)
  elif state=='connecting':self.stack.setCurrentWidget(self.wait);self.wait.show_state('loading')
  elif state in ('closing','closed','return_pending'):
   self.canvas.timer.stop();self.sound.bgm(None);self.sound.settings(False,self.sound.volume)
   self.closing_game=True;self.stack.setCurrentWidget(self.wait);self.wait.show_state('pending' if state=='return_pending' else state)
  elif state=='error':
   self.stack.setCurrentWidget(self.wait);self.wait.show_state('error',tr(MESSAGES.get(value.get('code'),tr('ゲーム用の接続を確認できません。 ')+value.get('code','NETWORK_ERROR'))))
  else:self.canvas.update_value(value)
 def begin_close(self):
  self.bottom_controls.hide();self.closing_game=True;self.canvas.busy=True;self.canvas.timer.stop();self.canvas.sync();self.stack.setCurrentWidget(self.wait);self.wait.show_state('closing');self.sound.bgm(None);self.sound.settings(False,self.sound.volume)
 def back_from_wait(self):
  if self.worker and self.worker.isRunning():self.owner.end_game()
  else:self.owner.restore_wallet()
 def retry_return(self):self.owner.retry_game_return()
 def acknowledge_result(self,ident):
  if self.worker:
   from nee_core.protocol import write_json
   try:write_json(self.worker.journal().with_name('shown.json'),{'result':ident})
   except OSError:__import__('nee_client.diagnosis',fromlist=['event']).event('game_display_record_failed',game_id='1')
 def age(self):
  if self.canvas.server_at and time.monotonic()-self.canvas.server_at>40:self.footer.setText(tr('Nee Light Chain ○ 再確認中 / 前回の情報です'))
 def command(self,kind,value=None):
  if self.worker:self.canvas.busy=True;self.canvas.sync();self.worker.action(kind,value)
 def deposit(self):
  if not self.canvas.ready or self.canvas.busy:return
  p=self.worker.play or {};scale=10**self.canvas.decimals;cap=self.canvas.contract['limits']['deposit_neeco']*scale;maximum=Decimal(min(cap-int(p.get('deposited','0')) if p.get('status') in ('SLOT_ACTIVE','NLSC_LOCKED') else cap,self.canvas.wallet or 0))/Decimal(scale)
  if maximum<=0:self.canvas.speak('anxious',tr('ウォレット残高・預入上限を確認してください。'));self.sound.se('ng');return
  d=QDialog(self);d.setWindowTitle(tr('ゲームへデポジット'));box=QVBoxLayout(d);box.addWidget(label(tr('NEECOをゲーム用に預けます。終了時は未使用分と確定当選分の残額が戻ります。'),13,wrap=True));field=QLineEdit(str(min(100,maximum)));field.setObjectName('slot-deposit-amount');box.addWidget(field);row=QHBoxLayout()
  for text,value in [('25',25),('100',100),('500',500),('MAX',maximum)]:
   b=QPushButton(text);b.clicked.connect(lambda _,v=value:field.setText(str(min(v,maximum))));row.addWidget(b)
  box.addLayout(row);feedback=QLabel('');box.addWidget(feedback);buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText(tr('預ける'));box.addWidget(buttons);buttons.rejected.connect(d.reject)
  def accept():
   try:
    n=Decimal(field.text());units=n*10**self.canvas.decimals
    if not n.is_finite() or n<=0 or units!=units.to_integral() or n>Decimal(str(maximum)):raise ValueError()
   except (InvalidOperation,ValueError):feedback.setText(tr('上限以内の正しいNEECO数量を入力してください。'));return
   d.accept();self.command('deposit',str(int(units)))
  buttons.accepted.connect(accept);d.exec()
 def cashout(self):
  if not self.closing_game:self.owner.end_game()
 def stop_audio(self):self.canvas.timer.stop();self.sound.close()

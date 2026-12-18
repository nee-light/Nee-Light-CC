"""Per-game rules and shared sound consent/volume settings."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QCheckBox,QSlider,QDialogButtonBox,QPlainTextEdit,QMessageBox
from . import model
from .language import tr


def set_enabled(owner,page,on):
 value=dict(owner.controller.settings.get('sound',{}));volume=page.sound.volume
 if volume>0:value['last_volume']=volume
 if on and volume==0:volume=max(1,min(100,value.get('last_volume',50)))
 value.update(enabled=bool(on),volume=volume);owner.controller.settings['sound']=value;model.save_settings(owner.controller.settings);page.sound.settings(bool(on),volume)


def sound_dialog(owner,initial=False,page=None):
 d=QDialog(owner);d.setWindowTitle(tr('サウンド'));layout=QVBoxLayout(d)
 info=QLabel(tr('サウンドをONにしますか？ BGMと効果音の共通音量を調整できます。'));info.setWordWrap(True);layout.addWidget(info)
 current=owner.controller.settings.get('sound',{'enabled':False,'volume':50});on=QCheckBox(tr('サウンド ON'));on.setChecked(current.get('enabled',False));layout.addWidget(on)
 volume=QSlider(Qt.Horizontal);volume.setRange(0,100);volume.setValue(current.get('volume',50));layout.addWidget(volume);amount=QLabel(str(volume.value())+'%');layout.addWidget(amount)
 def changed():
  amount.setText(str(volume.value())+'%')
  if page:page.sound.settings(on.isChecked(),volume.value())
 on.toggled.connect(changed);volume.valueChanged.connect(changed)
 buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);layout.addWidget(buttons);buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject)
 if d.exec()!=QDialog.Accepted:
  if page:page.sound.settings(current.get('enabled',False),current.get('volume',50))
  return False
 value=dict(current);value.update(enabled=on.isChecked(),volume=volume.value())
 if volume.value()>0:value['last_volume']=volume.value()
 owner.controller.settings['sound']=value;model.save_settings(owner.controller.settings)
 if page:page.sound.settings(on.isChecked(),volume.value())
 return True

def ask_sound(owner):return sound_dialog(owner,True)

def install(owner,bar,page):
 sound=bar.addMenu(tr('サウンド'));toggle=sound.addAction('ON');toggle.setCheckable(True)
 def sync(enabled,volume):
  blocked=toggle.blockSignals(True);toggle.setChecked(bool(enabled and volume>0));toggle.blockSignals(blocked)
 sync(page.sound.enabled,page.sound.volume);page.sound.changed.connect(sync);toggle.toggled.connect(page.set_sound_enabled)
 def configure():sound_dialog(owner,page=page)
 sound.addAction(tr('音量を調整…'),configure)
 help_menu=bar.addMenu(tr('ヘルプ'))
 def rules():
  from .slot_rules import RulesDialog
  RulesDialog(owner,page).exec()
 help_menu.addAction(tr('ゲームルール'),rules)

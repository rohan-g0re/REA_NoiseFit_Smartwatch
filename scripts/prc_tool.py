#!/usr/bin/env python3
"""prc_tool.py - read / write the PersimWear "CR" resource container (app.prc, customPanels.prc).

Python 3 stdlib only.  Format spec: docs/prc-format.md.

  prc_tool.py list FILE                 table of every locale entry (hash, name, offset, size, field4, type)
  prc_tool.py unpack FILE OUTDIR        files under their recovered names (unknown -> <hash>.bin) + _manifest.json
  prc_tool.py pack INDIR OUT.prc        rebuild from an unpack dir (byte-exact when nothing was edited)
  prc_tool.py snapinfo FILE             JerryScript snapshot header dump (FILE may be a .js snapshot or a .prc)
  prc_tool.py hash NAME [NAME...]       BKDR-131 name hash
  prc_tool.py build OUT.prc DIR         build a NEW container from a plain source tree (see build_prc)
  prc_tool.py --selftest                hash vectors + round trip on every pulled .prc that can be found

Library API (imported by app_build.py and friends):
  bkdr131(name) -> int
  djb2x(key) -> int                                  (string-table key hash)
  parse_prc(data) -> dict
  build_prc(files, locales=("default","en-US","th-TH"), per_locale=None) -> bytes
  build_strings(mapping) -> bytes / parse_strings(blob) -> list
"""
import json
import os
import struct
import sys

__all__ = ["bkdr131", "djb2x", "parse_prc", "build_prc", "build_strings", "parse_strings",
           "pool_name", "is_resource", "snapinfo", "KNOWN_NAMES"]

MASK = 0xFFFFFFFF
CR1 = b"CR\x01\x00"
CR2 = b"CR\x02\x00"
OUTER_ENTRY = 20      # u32 hash, u32 off, u32 size, char name[8]
TABLE_ENTRY = 16      # u32 hash, u32 off, u32 size, u32 field4
ALIGN = 4
CODE_EXTS = (".js", ".json", ".pld")


# --------------------------------------------------------------------------- hashes
def bkdr131(name):
    """Name hash used by both CR levels: h = h*131 + byte (UTF-8, no NUL), mod 2**32."""
    if isinstance(name, str):
        name = name.encode("utf-8")
    h = 0
    for c in name:
        h = (h * 131 + c) & MASK
    return h


def djb2x(key):
    """Key hash of the compiled string table (values/strings.bin): h=5381; h=(h*33)^byte."""
    if isinstance(key, str):
        key = key.encode("utf-8")
    h = 5381
    for c in key:
        h = ((h * 33) ^ c) & MASK
    return h


HASH_VECTORS = {
    "default": 0xDC8B8BF9, "en-US": 0xFBB23AF6, "th-TH": 0x02321785,
    "app.json": 0x8B5C306D, "app.js": 0x0A2E9022,
    "pages/mainWindow/mainWindow.js": 0x9C1BA413, "pages/mainWindow/mainWindow.pld": 0xE22684BE,
    "images/calculator.png": 0xFB80E100, "values/fonts.xml": 0xBDD37EE0, "values/strings.bin": 0xBE465CE2,
    "service/timerService.js": 0x11DCFA45,
}
DJB2X_VECTORS = {"app_name": 0x6A3D743C, "error": 0x09DE11BD, "tip": 0x0B8762E8}

# Names recovered by hashing candidates (all verified by hash AND by the name length implied by field4).
KNOWN_NAMES = """\
app.js
app.json
card_bg_images/bg.png
card_bg_images/bule.png
card_bg_images/green.png
card_bg_images/orange.png
card_bg_images/purple.png
card_bg_images/red.png
card_bg_images/steel_blue.png
fonts/Gilroy-Medium.ttf
images/Combined-Shape.png
images/Custom_button.png
images/Ellipse_17.png
images/Ellipse_340.png
images/Fill-4.png
images/Fill-6.png
images/Group.png
images/Group11.png
images/Group_1000005326.png
images/Group_link.png
images/Mask_group2.png
images/Mask_group3.png
images/Path_34201.png
images/Vector_battery.png
images/alb1.png
images/alb2.png
images/albumFloat.png
images/app.png
images/backdot.png
images/baifenbi.png
images/bg_2.png
images/black.png
images/blackBG.png
images/blackBG1.png
images/blue.png
images/bmsg_2.png
images/bondbg.png
images/box0.png
images/box1.png
images/boxdash.png
images/boxdash0.png
images/boxdash2.png
images/boxdash3.png
images/brief_bg.png
images/brightness.png
images/buttonbtn.png
images/calculate_BG.png
images/calculator.png
images/calculator_kuang1.png
images/calculator_kuang2.png
images/calculator_l.png
images/cancelBtn.png
images/charginglightning.png
images/clockbg.png
images/close_1.png
images/close_2.png
images/cloudy_baitian_widget.png
images/colon.png
images/controlBtn_bg.png
images/control_bg.png
images/custom.png
images/dailset.png
images/dial_bg.png
images/dial_dete.png
images/dial_jia.png
images/dianliangdi.png
images/downloading_icon.png
images/earphones.png
images/ellipse2427.png
images/factory_f.png
images/failed_icon.png
images/flashlight.png
images/flashlightOK.png
images/flashlightblack.png
images/hello.png
images/imageBox.png
images/jianhao.png
images/kown_bg.png
images/kuang_common.png
images/kuang_common1.png
images/kuang_common_btn.png
images/lngbg.png
images/lngoff.png
images/lngon.png
images/lucency_BG_1.png
images/lucency_BG_2.png
images/lucency_BG_3.png
images/message_delete.png
images/message_kuang.png
images/messremind_bg.png
images/msgIcon1.png
images/msg_.png
images/msg_01.png
images/msgalldetecancel.png
images/msgalldeteok.png
images/msglistdete_1.png
images/musicBG.png
images/music_0.png
images/music_1.png
images/noise_icon.png
images/nomessage.png
images/off_f.png
images/off_o.png
images/open_1.png
images/phone_1.png
images/poweroff.png
images/reboot_icon.png
images/redial_icon.png
images/remeasure.png
images/restart.png
images/scondcardmusic.png
images/seldot.png
images/selectkuang.png
images/shezhi_lanya_off.png
images/shezhi_lanya_on.png
images/shezhi_lanya_slider.png
images/shutdown_icon.png
images/slider_bar.png
images/slider_nor.png
images/software-update_icon.png
images/sos_hugingup.png
images/sos_hugingup1.png
images/sos_mic_disable.png
images/sos_mic_enable.png
images/sos_voice.png
images/successfully_icon.png
images/sure_butn.png
images/sure_butn_gray.png
images/tap_bg.png
images/tiaoguo_02.png
images/time_f.png
images/timelist.png
images/timelist_bg.png
images/timer1_button.png
images/timer1_ico.png
images/timer2_butn_start.png
images/timer2_butn_stop.png
images/timer_l.png
images/timercancel-gray.png
images/timercancel.png
images/timercancel_bg.png
images/tipBlu.png
images/tongzhi_xiangqin.png
images/tongzhi_xq_bg.png
images/tongzhi_xq_bg2.png
images/universal_f.png
images/watch_hours.png
images/watch_minutes.png
images/watch_seconds.png
images/weather_bg.png
images/widgetadd.png
images/widgetaddcard.png
images/xiaofei.png
images/xiaoxi_shangla.png
images/xiaoxi_tishi.png
images/xiaoxi_zanwuxiaoxi.png
images/yes.png
images/yuyin.png
images/yuyin_disabled.png
images/zujian_bg.png
images/zujian_delete.png
images/zz_BTheadset1.png
images/zz_about.png
images/zz_addmessage_success.png
images/zz_alarm.png
images/zz_alarm1.png
images/zz_alarm2.png
images/zz_allmessage_fail.png
images/zz_battery.png
images/zz_batterybg.png
images/zz_ble_close.png
images/zz_ble_con_.png
images/zz_ble_open.png
images/zz_bright1.png
images/zz_bt_close.png
images/zz_bt_open.png
images/zz_btoff.png
images/zz_bton.png
images/zz_cancel.png
images/zz_chaging.png
images/zz_chazha.png
images/zz_chazha1.png
images/zz_con.png
images/zz_con_.png
images/zz_dis.png
images/zz_discon.png
images/zz_discon_.png
images/zz_dnd0.png
images/zz_dnd1.png
images/zz_dnd10.png
images/zz_dnd11.png
images/zz_downloadapp.png
images/zz_downloadapp1.png
images/zz_drainage1.png
images/zz_indicate_charge.png
images/zz_indicate_dnd.png
images/zz_indicate_link.png
images/zz_indicate_lock.png
images/zz_indicate_reddot.png
images/zz_indicate_sleep.png
images/zz_liangdu0.png
images/zz_liangdu1.png
images/zz_liangdu10.png
images/zz_liangdu11.png
images/zz_liftlevel.png
images/zz_liftlevel1.png
images/zz_linght1.png
images/zz_lock.png
images/zz_lock0.png
images/zz_lock1.png
images/zz_moon.png
images/zz_next.png
images/zz_ok.png
images/zz_paishui.png
images/zz_paishui1.png
images/zz_phone.png
images/zz_pre.png
images/zz_ring1.png
images/zz_scanbg.png
images/zz_setting.png
images/zz_setting0.png
images/zz_setting1.png
images/zz_shoudian.png
images/zz_shoudian1.png
images/zz_up.png
images/zz_viceoff.png
images/zz_viceoff1.png
images/zz_viceon.png
images/zz_viceon1.png
imagescharge/charging1.png
imagescharge/charging10.png
imagescharge/charging11.png
imagescharge/charging12.png
imagescharge/charging13.png
imagescharge/charging14.png
imagescharge/charging15.png
imagescharge/charging16.png
imagescharge/charging17.png
imagescharge/charging18.png
imagescharge/charging19.png
imagescharge/charging2.png
imagescharge/charging20.png
imagescharge/charging3.png
imagescharge/charging4.png
imagescharge/charging5.png
imagescharge/charging6.png
imagescharge/charging7.png
imagescharge/charging8.png
imagescharge/charging9.png
imagescharge/charginglow1.png
imagescharge/charginglow10.png
imagescharge/charginglow11.png
imagescharge/charginglow12.png
imagescharge/charginglow13.png
imagescharge/charginglow14.png
imagescharge/charginglow15.png
imagescharge/charginglow16.png
imagescharge/charginglow17.png
imagescharge/charginglow18.png
imagescharge/charginglow19.png
imagescharge/charginglow2.png
imagescharge/charginglow20.png
imagescharge/charginglow3.png
imagescharge/charginglow4.png
imagescharge/charginglow5.png
imagescharge/charginglow6.png
imagescharge/charginglow7.png
imagescharge/charginglow8.png
imagescharge/charginglow9.png
imagesdrainage/drainage_end1.png
imagesdrainage/drainage_end10.png
imagesdrainage/drainage_end11.png
imagesdrainage/drainage_end12.png
imagesdrainage/drainage_end13.png
imagesdrainage/drainage_end14.png
imagesdrainage/drainage_end15.png
imagesdrainage/drainage_end16.png
imagesdrainage/drainage_end17.png
imagesdrainage/drainage_end18.png
imagesdrainage/drainage_end2.png
imagesdrainage/drainage_end3.png
imagesdrainage/drainage_end4.png
imagesdrainage/drainage_end5.png
imagesdrainage/drainage_end6.png
imagesdrainage/drainage_end7.png
imagesdrainage/drainage_end8.png
imagesdrainage/drainage_end9.png
imagesdrainage/drainage_start1.png
imagesdrainage/drainage_start10.png
imagesdrainage/drainage_start11.png
imagesdrainage/drainage_start12.png
imagesdrainage/drainage_start13.png
imagesdrainage/drainage_start14.png
imagesdrainage/drainage_start15.png
imagesdrainage/drainage_start16.png
imagesdrainage/drainage_start17.png
imagesdrainage/drainage_start18.png
imagesdrainage/drainage_start19.png
imagesdrainage/drainage_start2.png
imagesdrainage/drainage_start20.png
imagesdrainage/drainage_start21.png
imagesdrainage/drainage_start22.png
imagesdrainage/drainage_start23.png
imagesdrainage/drainage_start24.png
imagesdrainage/drainage_start25.png
imagesdrainage/drainage_start26.png
imagesdrainage/drainage_start27.png
imagesdrainage/drainage_start28.png
imagesdrainage/drainage_start3.png
imagesdrainage/drainage_start4.png
imagesdrainage/drainage_start5.png
imagesdrainage/drainage_start6.png
imagesdrainage/drainage_start7.png
imagesdrainage/drainage_start8.png
imagesdrainage/drainage_start9.png
imageslist/Femalehealth_l.png
imageslist/alarm_l.png
imageslist/breathe_l.png
imageslist/calculator_l.png
imageslist/calladress_l.png
imageslist/callrecently_l.png
imageslist/compass_l.png
imageslist/data_l.png
imageslist/drink_l.png
imageslist/hr_l.png
imageslist/onekeyhealthquery_l.png
imageslist/pressure_l.png
imageslist/sleep_l.png
imageslist/soundRecorder_l.png
imageslist/spo2_l.png
imageslist/sport_l.png
imageslist/stopwatch_l.png
imageslist/timer_l.png
imagesnotify/Group_1000005326.png
imagesnotify/msg_bg.png
imagesnotify/msg_zi.png
imagesnotify/msgbackbg.png
imagesnotify/msgdete.png
imagesnotify/msglistdete.png
imagesnotify/msgno.png
imagesnotify/msgnumbg.png
imagesnotify/msgpopupbg.png
imagesnotify/noti_default1.png
imagesnotify/noti_default11.png
imagesnotify/noti_default12.png
imagesnotify/noti_default2.png
imagesnotify/noti_dingtalk1.png
imagesnotify/noti_dingtalk2.png
imagesnotify/noti_duanxin1.png
imagesnotify/noti_duanxin2.png
imagesnotify/noti_facebook1.png
imagesnotify/noti_facebook2.png
imagesnotify/noti_gmail1.png
imagesnotify/noti_gmail2.png
imagesnotify/noti_instagram1.png
imagesnotify/noti_instagram2.png
imagesnotify/noti_kakaotalk1.png
imagesnotify/noti_kakaotalk2.png
imagesnotify/noti_line1.png
imagesnotify/noti_line2.png
imagesnotify/noti_linkedin1.png
imagesnotify/noti_linkedin2.png
imagesnotify/noti_messenger1.png
imagesnotify/noti_messenger2.png
imagesnotify/noti_missedcall1.png
imagesnotify/noti_missedcall2.png
imagesnotify/noti_netflix1.png
imagesnotify/noti_netflix2.png
imagesnotify/noti_ota1.png
imagessecond/weather_0.png
imagessecond/weather_0_moon.png
imagessecond/weather_1.png
imagessecond/weather_10.png
imagessecond/weather_11.png
imagessecond/weather_12.png
imagessecond/weather_13.png
imagessecond/weather_13_moon.png
imagessecond/weather_14.png
imagessecond/weather_15.png
imagessecond/weather_16.png
imagessecond/weather_17.png
imagessecond/weather_18.png
imagessecond/weather_18_moon.png
imagessecond/weather_19.png
imagessecond/weather_1_moon.png
imagessecond/weather_2.png
imagessecond/weather_20.png
imagessecond/weather_21.png
imagessecond/weather_22.png
imagessecond/weather_23.png
imagessecond/weather_24.png
imagessecond/weather_25.png
imagessecond/weather_26.png
imagessecond/weather_27.png
imagessecond/weather_28.png
imagessecond/weather_29.png
imagessecond/weather_3.png
imagessecond/weather_30.png
imagessecond/weather_31.png
imagessecond/weather_3_moon.png
imagessecond/weather_4.png
imagessecond/weather_42.png
imagessecond/weather_43.png
imagessecond/weather_5.png
imagessecond/weather_53.png
imagessecond/weather_6.png
imagessecond/weather_7.png
imagessecond/weather_8.png
imagessecond/weather_9.png
imagessecond/weather_99.png
imagessecondcut/Alarmimg.png
imagessecondcut/Alipay0.png
imagessecondcut/Alipay1.png
imagessecondcut/BloodOxygen0.png
imagessecondcut/BloodOxygen1.png
imagessecondcut/BreathingTraining0.png
imagessecondcut/BreathingTraining1.png
imagessecondcut/Calculator0.png
imagessecondcut/Calculator1.png
imagessecondcut/CallAdress0.png
imagessecondcut/CallAdress1.png
imagessecondcut/CallRecently0.png
imagessecondcut/CallRecently1.png
imagessecondcut/Compass0.png
imagessecondcut/Compass1.png
imagessecondcut/DrinkWater0.png
imagessecondcut/DrinkWater1.png
imagessecondcut/DrinkWaterimg.png
imagessecondcut/Femalehealth0.png
imagessecondcut/Femalehealth1.png
imagessecondcut/Heartrate0.png
imagessecondcut/Heartrate1.png
imagessecondcut/OnekeyHealthQuery0.png
imagessecondcut/OnekeyHealthQuery1.png
imagessecondcut/Pressure0.png
imagessecondcut/Pressure1.png
imagessecondcut/Sleep0.png
imagessecondcut/Sleep1.png
imagessecondcut/SoundRecorder0.png
imagessecondcut/SoundRecorder1.png
imagessecondcut/SoundRecorderimg.png
imagessecondcut/Sport0.png
imagessecondcut/Sport1.png
imagessecondcut/StopWatch0.png
imagessecondcut/StopWatch1.png
imagessecondcut/StopWatchimg.png
imagessecondcut/Timer0.png
imagessecondcut/Timer1.png
imagessecondcut/Timerimg.png
imagessecondcut/WeChat0.png
imagessecondcut/WeChat1.png
imagessecondcut/WeChatPay0.png
imagessecondcut/WeChatPay1.png
imagessecondcut/editimg.png
imagessecondcut/otaimg.png
imagessecondcut/slider0.png
imagessecondcut/slider1.png
imageswidgeticon/btnbg_0.png
imageswidgeticon/btnbg_1.png
imageswidgeticon/btnbg_2.png
imageswidgeticon/dete_Red.png
imageswidgeticon/heartrateWidget_0.png
imageswidgeticon/heartrateWidget_1.png
imageswidgeticon/musicplayerWidget_0.png
imageswidgeticon/musicplayerWidget_1.png
imageswidgeticon/nosel_0.png
imageswidgeticon/nosel_1.png
imageswidgeticon/sel_dark.png
imageswidgeticon/sel_light.png
imageswidgeticon/sleepWidget_0.png
imageswidgeticon/sleepWidget_1.png
imageswidgeticon/sort_0.png
imageswidgeticon/sort_1.png
imageswidgeticon/weatherWidget_0.png
imageswidgeticon/weatherWidget_1.png
imageswidgeticon/widgetadd.png
modules/CalcTitlePanel.js
modules/TimerTitlePanel.js
modules/calcOperation.js
modules/cellularMenu.js
modules/createTick.js
modules/dataOperation.js
modules/dndModel.js
modules/exceptionHandler.js
modules/fisheyeList.js
modules/followTouch.js
modules/heartrate.js
modules/initAppData.js
modules/listMenu.js
modules/lockscreenmanager.js
modules/menuManagement.js
modules/notification.js
modules/offScreenOrNormallyOn.js
modules/privatetoptitle.js
modules/resultOperation.js
modules/rtc.js
modules/secondScreen.js
modules/shortcutBar.js
modules/sleepmodemanager.js
modules/sportReminder.js
modules/threeColList.js
modules/widgetMgmt.js
modules/widgetShowMgmt.js
pages/Hello/Hello.js
pages/Hello/Hello.pld
pages/aboutDevice/aboutDevice.js
pages/aboutDevice/aboutDevice.pld
pages/albumflaotpage/albumflaotpage.js
pages/albumflaotpage/albumflaotpage.pld
pages/appList/appList.js
pages/appList/appList.pld
pages/bleabout/bleabout.js
pages/bleabout/bleabout.pld
pages/charge/charge.js
pages/charge/charge.pld
pages/custom/custom.js
pages/custom/custom.pld
pages/customDialBrightnessPage/customDialBrightnessPage.js
pages/customDialBrightnessPage/customDialBrightnessPage.pld
pages/customizePageSettings/customizePageSettings.js
pages/customizePageSettings/customizePageSettings.pld
pages/dialsMgmt/dialsMgmt.js
pages/dialsMgmt/dialsMgmt.pld
pages/drainage/drainage.js
pages/drainage/drainage.pld
pages/dutabout/dutabout.js
pages/dutabout/dutabout.pld
pages/endTime/endTime.js
pages/endTime/endTime.pld
pages/flashlightPage/flashlightPage.js
pages/flashlightPage/flashlightPage.pld
pages/guideMain/guideMain.js
pages/guideMain/guideMain.pld
pages/lngChoose/lngChoose.js
pages/lngChoose/lngChoose.pld
pages/lockscreenpage/lockscreenpage.js
pages/lockscreenpage/lockscreenpage.pld
pages/lowpowerRemind/lowpowerRemind.js
pages/lowpowerRemind/lowpowerRemind.pld
pages/mainWindow/mainWindow.js
pages/mainWindow/mainWindow.pld
pages/msgDetail/msgDetail.js
pages/msgDetail/msgDetail.pld
pages/msgTips/msgTips.js
pages/msgTips/msgTips.pld
pages/msglistctrl/msglistctrl.js
pages/msglistctrl/msglistctrl.pld
pages/msgpopuppage/msgpopuppage.js
pages/msgpopuppage/msgpopuppage.pld
pages/offscreendialdisplay/offscreendialdisplay.js
pages/offscreendialdisplay/offscreendialdisplay.pld
pages/pairedPhone/pairedPhone.js
pages/pairedPhone/pairedPhone.pld
pages/powerSaveRemind/powerSaveRemind.js
pages/powerSaveRemind/powerSaveRemind.pld
pages/scanCode/scanCode.js
pages/scanCode/scanCode.pld
pages/secondScreenedit1/secondScreenedit1.js
pages/secondScreenedit1/secondScreenedit1.pld
pages/secondScreenedit2/secondScreenedit2.js
pages/secondScreenedit2/secondScreenedit2.pld
pages/shortcurtTips/shortcurtTips.js
pages/shortcurtTips/shortcurtTips.pld
pages/shutdownOrRestart/shutdownOrRestart.js
pages/shutdownOrRestart/shutdownOrRestart.pld
pages/sleepModeIndex/sleepModeIndex.js
pages/sleepModeIndex/sleepModeIndex.pld
pages/softVersionRem/softVersionRem.js
pages/softVersionRem/softVersionRem.pld
pages/sosflaotpage/sosflaotpage.js
pages/sosflaotpage/sosflaotpage.pld
pages/startUpAnima/startUpAnima.js
pages/startUpAnima/startUpAnima.pld
pages/timing/timing.js
pages/timing/timing.pld
pages/tip/tip.js
pages/tip/tip.pld
pages/wearinghandopen/wearinghandopen.js
pages/wearinghandopen/wearinghandopen.pld
pages/widgetMgmt/widgetMgmt.js
pages/widgetMgmt/widgetMgmt.pld
pages/widgetMgmtadd/widgetMgmtadd.js
pages/widgetMgmtadd/widgetMgmtadd.pld
panels/addWidgetItem.pld
panels/arcMenuItem.pld
panels/custDialMgmtItem.pld
panels/customltem.pld
panels/dialMgmtItem.pld
panels/downloadProgress.pld
panels/dropClear.pld
panels/emptypanel.pld
panels/fisheyeMenuItem.pld
panels/historicalTimeItem.pld
panels/indicatoritem.pld
panels/listMenuItem.pld
panels/lngItem.pld
panels/lngItem1.pld
panels/messagesTip.pld
panels/msgDeleteall.pld
panels/msgItem.pld
panels/msgItemHide.pld
panels/msg_panel.pld
panels/msglistitem.pld
panels/msgotaitem.pld
panels/mulTextItem.pld
panels/multiTextItem.pld
panels/multiValItem.pld
panels/nomsg.pld
panels/privatetitlepanel.pld
panels/scrollBarRight.pld
panels/secondScreenDailyBrief.pld
panels/secondScreenItem.pld
panels/secondScreenVA.pld
panels/secondScreenWether.pld
panels/secondScreenlistctrl.pld
panels/secondScreenmsgItem.pld
panels/secondScreenmsgotaItem.pld
panels/secondScreenmusic.pld
panels/secondScreenshortbtn.pld
panels/secondScreenshortpanel.pld
panels/shortcut_panel.pld
panels/shortcutimg.pld
panels/switchItem.pld
panels/title.pld
panels/titleItem.pld
panels/titlePanel.pld
panels/widgetItempanel.pld
panels/widgetMgmtItem.pld
panels/widgetPanel.pld
panels/widgetaddItempanel.pld
panels/widgetaddItempanel1.pld
panels/widgetokItempanel.pld
service/timerService.js
values/fonts.xml
values/strings.bin
""".split("\n")
_KNOWN = {bkdr131(n): n for n in KNOWN_NAMES if n}


# --------------------------------------------------------------------------- naming conventions
def is_resource(name):
    """Files outside the code pass: everything that is not .js/.json/.pld (images, values/*.xml, values/strings.bin)."""
    return not name.endswith(CODE_EXTS)


def pool_name(name, locale="default"):
    """The (unstored) source path whose running length field4 counts.

    code:      'pages/x/x.js'          -> 'pages/x/x.js'
    resource:  'images/a.png'          -> 'res/images/a.png'
    localized: 'values/fonts.xml',en-US-> 'res/values-en-US/fonts.xml'   (Android-style qualifier)
    Only len() of this string is observable in the container.
    """
    if not is_resource(name):
        return name
    if locale == "default":
        return "res/" + name
    head, sep, tail = name.partition("/")
    if not sep:
        return "res-%s/%s" % (locale, name)
    return "res/%s-%s/%s" % (head, locale, tail)


def _align(n, a=ALIGN):
    return (-n) % a


# --------------------------------------------------------------------------- parsing
def parse_prc(data):
    if data[:4] != CR1:
        raise ValueError("not a CR v1 container (magic %r)" % data[:4])
    n = struct.unpack_from("<I", data, 4)[0]
    locales = []
    for i in range(n):
        base = 8 + OUTER_ENTRY * i
        h, off, size = struct.unpack_from("<III", data, base)
        raw = data[base + 12:base + 20]
        if data[off:off + 4] != CR2:
            raise ValueError("locale table %d: bad magic" % i)
        cnt = struct.unpack_from("<I", data, off + 4)[0]
        if size != 8 + TABLE_ENTRY * cnt:
            raise ValueError("locale table %d: size %d != 8+16*%d" % (i, size, cnt))
        ents = [struct.unpack_from("<IIII", data, off + 8 + TABLE_ENTRY * j) for j in range(cnt)]
        locales.append({"hash": h, "off": off, "size": size,
                        "name": raw.rstrip(b"\0").decode("ascii", "replace"), "name_raw": raw,
                        "entries": [{"hash": e[0], "off": e[1], "size": e[2], "field4": e[3]} for e in ents]})
    return {"count": n, "locales": locales}


def magic_type(blob):
    m = blob[:4]
    if m == b"JRRY":
        return "jerry-snapshot"
    if m == b"PGF\0":
        return "pgf-image"
    if m == b"PLB\0":
        return "plb-layout"
    if m == b"\x89PNG":
        return "png"
    if blob[:5] == b"<?xml":
        return "xml"
    if blob[:1] in (b"{", b"["):
        return "json"
    try:
        parse_strings(blob)
        return "strings-table"
    except Exception:
        return "bin"


def name_for(h, extra=None):
    if extra and h in extra:
        return extra[h]
    return _KNOWN.get(h)


def _candidate_names(data, info):
    """Cheap extra name recovery: printable strings inside non-image blobs, with common dirs/exts."""
    import re
    want = {e["hash"] for L in info["locales"] for e in L["entries"]} - set(_KNOWN)
    if not want:
        return {}
    found = {}
    seen = set()
    for L in info["locales"]:
        for e in L["entries"]:
            if (e["off"], e["size"]) in seen:
                continue
            seen.add((e["off"], e["size"]))
            blob = data[e["off"]:e["off"] + e["size"]]
            if blob[:4] in (b"PGF\0", b"\x89PNG"):
                continue
            for s in set(re.findall(rb"[A-Za-z0-9_./-]{2,120}", blob)):
                s = s.decode().lstrip("/").split("#")[-1]
                stem = os.path.splitext(s)[0]
                b = stem.split("/")[-1]
                for c in (s, stem + ".js", stem + ".pld", stem + ".png", stem + ".json",
                          "pages/%s/%s.js" % (b, b), "pages/%s/%s.pld" % (b, b), "modules/%s.js" % b,
                          "images/%s.png" % b, "panels/%s.pld" % b):
                    h = bkdr131(c)
                    if h in want:
                        found[h] = c
    return found


# --------------------------------------------------------------------------- list / unpack / pack
def cmd_list(path):
    data = open(path, "rb").read()
    info = parse_prc(data)
    extra = _candidate_names(data, info)
    print("%s: %d bytes, %d locales" % (path, len(data), info["count"]))
    for L in info["locales"]:
        print("== locale %-8s hash=%08x table@%d size=%d entries=%d" % (
            L["name"], L["hash"], L["off"], L["size"], len(L["entries"])))
        known = 0
        for e in sorted(L["entries"], key=lambda e: e["field4"]):
            nm = name_for(e["hash"], extra)
            known += nm is not None
            print("  %08x off=%9d size=%8d field4=%#7x %-15s %s" % (
                e["hash"], e["off"], e["size"], e["field4"], magic_type(data[e["off"]:e["off"] + e["size"]]),
                nm or "?"))
        print("  names known: %d/%d" % (known, len(L["entries"])))


def _safe(name):
    parts = [p for p in name.split("/") if p not in ("", ".", "..")]
    return "/".join(parts) if parts else None


def unpack(path, outdir):
    data = open(path, "rb").read()
    info = parse_prc(data)
    extra = _candidate_names(data, info)
    # blobs in file order
    blobs = {}
    for li, L in enumerate(info["locales"]):
        for e in L["entries"]:
            key = (e["off"], e["size"])
            blobs.setdefault(key, {"off": e["off"], "size": e["size"], "refs": []})["refs"].append((li, e["hash"]))
    order = sorted(blobs.values(), key=lambda b: b["off"])
    hdr_end = 8 + OUTER_ENTRY * info["count"]
    pos = hdr_end
    used = set()
    manifest_blobs = []
    for i, b in enumerate(order):
        pad = data[pos:b["off"]]
        if b["off"] < pos:
            raise ValueError("overlapping blobs at %d" % b["off"])
        li, h = b["refs"][0]
        nm = name_for(h, extra)
        rel = _safe(nm) if nm else None
        if rel is None:
            rel = "%08x.bin" % h
        if li != 0:
            rel = "@%s/%s" % (info["locales"][li]["name"], rel)
        base, k = rel, 1
        while rel in used:
            k += 1
            rel = "%s.%d" % (base, k)
        used.add(rel)
        b["id"] = i
        fp = os.path.join(outdir, *rel.split("/"))
        os.makedirs(os.path.dirname(fp) or outdir, exist_ok=True)
        with open(fp, "wb") as f:
            f.write(data[b["off"]:b["off"] + b["size"]])
        mb = {"id": i, "path": rel, "size": b["size"], "offset": b["off"], "hash": "%08x" % h,
              "name": nm, "type": magic_type(data[b["off"]:b["off"] + b["size"]])}
        if pad != b"\0" * _align(pos):
            mb["pad_hex"] = pad.hex()
        manifest_blobs.append(mb)
        pos = b["off"] + b["size"]
    idx = {(b["off"], b["size"]): b["id"] for b in order}
    locs = []
    for L in sorted(info["locales"], key=lambda L: L["off"]):
        pad = data[pos:L["off"]]
        ent = {"name": L["name"], "name_raw_hex": L["name_raw"].hex(), "hash": "%08x" % L["hash"],
               "offset": L["off"],
               "entries": [{"hash": "%08x" % e["hash"], "blob": idx[(e["off"], e["size"])], "field4": e["field4"],
                            "name": name_for(e["hash"], extra)} for e in L["entries"]]}
        if pad != b"\0" * _align(pos):
            ent["pad_hex"] = pad.hex()
        locs.append((L, ent))
        pos = L["off"] + L["size"]
    outer_order = [L["name"] for L in info["locales"]]
    manifest = {
        "format": "CR v1 / CR v2 (PersimWear app.prc)",
        "source": os.path.basename(path), "source_size": len(data),
        "outer_order": outer_order,
        "table_order": [ent["name"] for _, ent in locs],
        "locales": {ent["name"]: ent for _, ent in locs},
        "blobs": manifest_blobs,
        "trailer_hex": data[pos:].hex(),
    }
    with open(os.path.join(outdir, "_manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    return manifest


def pack(indir, out=None):
    """Rebuild from an unpack dir.  Offsets are recomputed (4-byte alignment), so edited files of a
    different size are fine; names/hashes/field4/order come from _manifest.json."""
    man = json.load(open(os.path.join(indir, "_manifest.json")))
    n = len(man["outer_order"])
    body = bytearray(8 + OUTER_ENTRY * n)
    offs = {}
    for b in man["blobs"]:
        blob = open(os.path.join(indir, *b["path"].split("/")), "rb").read()
        if "pad_hex" in b and len(blob) == b["size"]:
            body += bytes.fromhex(b["pad_hex"])
        else:
            body += b"\0" * _align(len(body))
        offs[b["id"]] = (len(body), len(blob))
        body += blob
    tables = {}
    for name in man["table_order"]:
        L = man["locales"][name]
        if "pad_hex" in L:
            body += bytes.fromhex(L["pad_hex"])
        else:
            body += b"\0" * _align(len(body))
        t = bytearray(CR2 + struct.pack("<I", len(L["entries"])))
        for e in L["entries"]:
            o, s = offs[e["blob"]]
            t += struct.pack("<IIII", int(e["hash"], 16), o, s, e["field4"])
        tables[name] = (len(body), len(t))
        body += t
    body += bytes.fromhex(man.get("trailer_hex", ""))
    body[0:8] = CR1 + struct.pack("<I", n)
    for i, name in enumerate(man["outer_order"]):
        L = man["locales"][name]
        o, s = tables[name]
        struct.pack_into("<III", body, 8 + OUTER_ENTRY * i, int(L["hash"], 16), o, s)
        body[8 + OUTER_ENTRY * i + 12:8 + OUTER_ENTRY * i + 20] = bytes.fromhex(L["name_raw_hex"])
    data = bytes(body)
    if out:
        with open(out, "wb") as f:
            f.write(data)
    return data


# --------------------------------------------------------------------------- building new containers
def build_prc(files, locales=("default", "en-US", "th-TH"), per_locale=None):
    """Build a CR v1 container from scratch.

    files       {runtime path: bytes} for the default locale, e.g. {"app.js": snap, "app.json": b"{..}",
                 "pages/mainWindow/mainWindow.js": snap, "pages/mainWindow/mainWindow.pld": plb,
                 "images/icon.png": pgf, "values/strings.bin": build_strings({...})}
    locales     locale names in outer-header order; the first one is the fallback ("default").
    per_locale  {locale: {runtime path: bytes}} overrides (or additions) stored as separate blobs for that
                locale, like the firmware's res/values-<locale>/ files.  Omitted locales share every default blob.

    Conventions reproduced (docs/prc-format.md):  body starts right after the outer header; default blobs in
    pool order = code files (.js/.json/.pld) sorted by byte value, then resources sorted by 'res/<path>';
    then each further locale's override blobs in that same order; every blob and table 4-byte aligned with
    zero padding; locale tables at the end in locale order; each table's entries sorted by name hash;
    field4 = 8 + 16*count + running sum of (len(pool_name)+1) in pool order.
    """
    per_locale = dict(per_locale or {})
    locales = list(locales)
    base_files = dict(files)
    base_files.update(per_locale.pop(locales[0], {}) or {})
    ents = {}
    for loc in locales:
        ov = per_locale.get(loc, {}) or {}
        ents[loc] = [(bkdr131(n), n, pool_name(n, loc if n in ov else "default"), (loc, n) if n in ov else (locales[0], n))
                     for n in _pool_order(set(base_files) | set(ov))]
    return _assemble(locales, ents, {(locales[0], n): d for n, d in base_files.items()},
                     {(loc, n): d for loc, ov in per_locale.items() for n, d in (ov or {}).items()})


def _pool_order(names):
    code = sorted((n for n in names if not is_resource(n)), key=lambda s: s.encode())
    res = sorted((n for n in names if is_resource(n)), key=lambda s: pool_name(s).encode())
    return code + res


def _assemble(locales, ents, base_blobs, ov_blobs):
    """ents[loc] = [(hash, name, poolname, blobkey)] in pool order. Blob keys map to bytes."""
    hashes = {}
    for loc in locales:
        seen = {}
        for h, n, _, _ in ents[loc]:
            if h in seen and seen[h] != n:
                raise ValueError("hash collision: %r and %r" % (seen[h], n))
            seen[h] = n
    n_loc = len(locales)
    body = bytearray(8 + OUTER_ENTRY * n_loc)
    where = {}
    # default blobs in default pool order, then each locale's overrides in its pool order
    for loc in locales:
        for h, n, pn, key in ents[loc]:
            if key in where:
                continue
            blob = base_blobs[key] if key[0] == locales[0] else ov_blobs[key]
            body += b"\0" * _align(len(body))
            where[key] = (len(body), len(blob))
            body += blob
    tables = []
    for loc in locales:
        body += b"\0" * _align(len(body))
        cnt = len(ents[loc])
        f4 = 8 + TABLE_ENTRY * cnt
        rows = []
        for h, n, pn, key in ents[loc]:
            o, s = where[key]
            rows.append((h, o, s, f4))
            f4 += len(pn.encode()) + 1
        t = bytearray(CR2 + struct.pack("<I", cnt))
        for r in sorted(rows):
            t += struct.pack("<IIII", *r)
        tables.append((len(body), len(t)))
        body += t
    body[0:8] = CR1 + struct.pack("<I", n_loc)
    for i, loc in enumerate(locales):
        raw = loc.encode("ascii")
        if len(raw) > 8:
            raise ValueError("locale name longer than 8 bytes: %r" % loc)
        struct.pack_into("<III8s", body, 8 + OUTER_ENTRY * i, bkdr131(loc), tables[i][0], tables[i][1], raw)
    return bytes(body)


def rebuild_from_container(data, names=None):
    """Re-derive a container with build conventions from an existing one: uses real names where known and,
    for unknown hashes, the pool-name LENGTH implied by field4 (sort slot taken from file order).  Used by the
    selftest to prove the ordering / field4 / alignment rules are the firmware's."""
    info = parse_prc(data)
    locales = [L["name"] for L in info["locales"]]
    ents = {}
    base_blobs, ov_blobs = {}, {}
    def_off = {(e["off"], e["size"]) for e in info["locales"][0]["entries"]}
    for L in info["locales"]:
        es = sorted(L["entries"], key=lambda e: e["field4"])
        row = []
        for i, e in enumerate(es):
            nm = (names or {}).get(e["hash"]) or _KNOWN.get(e["hash"]) or "#%08x" % e["hash"]
            plen = (es[i + 1]["field4"] - e["field4"] - 1) if i + 1 < len(es) else 0
            pn = "x" * plen
            ref = (e["off"], e["size"])
            key = (locales[0] if ref in def_off else L["name"], e["hash"])
            blob = data[e["off"]:e["off"] + e["size"]]
            (base_blobs if key[0] == locales[0] else ov_blobs)[key] = blob
            row.append((e["hash"], nm, pn, key))
        ents[L["name"]] = row
    return _assemble(locales, ents, base_blobs, ov_blobs)


def check_conventions(data):
    """Return a list of violations of the documented naming/order rules among KNOWN names."""
    info = parse_prc(data)
    bad = []
    for L in info["locales"]:
        es = sorted(L["entries"], key=lambda e: e["field4"])
        ov = L is not info["locales"][0]
        def_hashes = {(e["hash"], e["off"]) for e in info["locales"][0]["entries"]}
        known = []
        for i, e in enumerate(es):
            nm = _KNOWN.get(e["hash"])
            if nm is None:
                continue
            loc = L["name"] if (ov and (e["hash"], e["off"]) not in def_hashes) else "default"
            if i + 1 < len(es):
                plen = es[i + 1]["field4"] - e["field4"] - 1
                if plen != len(pool_name(nm, loc).encode()):
                    bad.append("%s %s: pool len %d != %d" % (L["name"], nm, plen, len(pool_name(nm, loc))))
            known.append(nm)
        if known != _pool_order(set(known)):
            first = next(i for i, (a, b) in enumerate(zip(known, _pool_order(set(known)))) if a != b)
            bad.append("%s: order differs at %r" % (L["name"], known[first]))
        if es and es[0]["field4"] != 8 + TABLE_ENTRY * len(es):
            bad.append("%s: field4 base" % L["name"])
        if [e["hash"] for e in L["entries"]] != sorted(e["hash"] for e in L["entries"]):
            bad.append("%s: table not sorted by hash" % L["name"])
    return bad


def build_from_dir(srcdir, locales=("default", "en-US", "th-TH")):
    """Plain tree -> container. Files under '@<locale>/' are that locale's overrides."""
    files, per = {}, {}
    for root, _, fns in os.walk(srcdir):
        for fn in fns:
            fp = os.path.join(root, fn)
            rel = os.path.relpath(fp, srcdir).replace(os.sep, "/")
            if rel == "_manifest.json":
                continue
            if rel.startswith("@"):
                loc, _, rest = rel[1:].partition("/")
                per.setdefault(loc, {})[rest] = open(fp, "rb").read()
            else:
                files[rel] = open(fp, "rb").read()
    return build_prc(files, locales, per)


# --------------------------------------------------------------------------- string table (values/strings.bin)
def parse_strings(blob):
    cnt = struct.unpack_from("<I", blob, 0)[0]
    if cnt > 100000 or 4 + 12 * cnt > len(blob):
        raise ValueError("not a string table")
    out = []
    for i in range(cnt):
        h, off, ln = struct.unpack_from("<III", blob, 4 + 12 * i)
        if off + ln > len(blob):
            raise ValueError("string out of range")
        out.append((h, blob[off:off + ln].decode("utf-8")))
    return out


def build_strings(mapping):
    """{key: text} -> values/strings.bin. Entries sorted by djb2x(key); text stored back to back, no NULs."""
    rows = sorted((djb2x(k), v.encode("utf-8")) for k, v in mapping.items())
    head = bytearray(struct.pack("<I", len(rows)))
    pos = 4 + 12 * len(rows)
    data = bytearray()
    for h, v in rows:
        head += struct.pack("<III", h, pos + len(data), len(v))
        data += v
    return bytes(head + data)


# --------------------------------------------------------------------------- JerryScript snapshot
SNAP_FLAGS = {0x1: "HAS_REGEX_LITERAL", 0x2: "HAS_CLASS_LITERAL", 0x100: "FOUR_BYTE_CPOINTER"}


def snapinfo(blob):
    if blob[:4] != b"JRRY":
        raise ValueError("not a JerryScript snapshot")
    magic, ver, flags, lit_off, nfun = struct.unpack_from("<4sIIII", blob, 0)
    funcs = list(struct.unpack_from("<%dI" % nfun, blob, 20))
    lits, pos = [], lit_off
    while pos + 2 <= len(blob):          # heuristic walk: [u16 len][utf8] aligned 2, or 8-byte double
        ln = struct.unpack_from("<H", blob, pos)[0]
        try:
            if pos + 2 + ln > len(blob):
                raise ValueError
            s = blob[pos + 2:pos + 2 + ln].decode("utf-8")
            lits.append(s)
            pos += 2 + ln + ((2 + ln) & 1)
        except ValueError:
            lits.append(struct.unpack_from("<d", blob, pos)[0] if pos + 8 <= len(blob) else None)
            pos += 8
    return {"magic": magic.decode(), "version": ver, "global_flags": flags,
            "flag_names": [v for k, v in SNAP_FLAGS.items() if flags & k],
            "lit_table_offset": lit_off, "number_of_funcs": nfun,
            "func_offsets": funcs, "size": len(blob), "literals": lits}


def cmd_snapinfo(path):
    data = open(path, "rb").read()
    targets = []
    if data[:4] == CR1:
        info = parse_prc(data)
        seen = set()
        for e in info["locales"][0]["entries"]:
            if data[e["off"]:e["off"] + 4] == b"JRRY" and e["off"] not in seen:
                seen.add(e["off"])
                targets.append((name_for(e["hash"]) or "%08x" % e["hash"], data[e["off"]:e["off"] + e["size"]]))
    else:
        targets.append((path, data))
    for nm, blob in targets:
        s = snapinfo(blob)
        print("%s: %s v%d flags=%#x %s lit_table_offset=%d funcs=%d size=%d" % (
            nm, s["magic"], s["version"], s["global_flags"], "|".join(s["flag_names"]),
            s["lit_table_offset"], s["number_of_funcs"], s["size"]))
        print("  func_offsets:", " ".join("%#x%s" % (o & ~1, "(eval)" if o & 1 else "") for o in s["func_offsets"]))
        strs = [x for x in s["literals"] if isinstance(x, str)]
        print("  literals (%d, heuristic): %s" % (len(s["literals"]), json.dumps(strs[:60], ensure_ascii=False)))


# --------------------------------------------------------------------------- selftest
def _sample_paths():
    roots = []
    if os.environ.get("PRC_SAMPLES"):
        roots.append(os.environ["PRC_SAMPLES"])
    here = os.path.dirname(os.path.abspath(__file__))
    roots += ["/home/user/wd/watch-dump/system", "/tmp/wd/watch-dump/system",
              os.path.join(here, "..", "watch-dump", "system"), os.path.join(here, "..", "..", "wd", "watch-dump", "system")]
    out = []
    for r in roots:
        if os.path.isdir(r):
            for root, _, fns in os.walk(r):
                out += [os.path.join(root, f) for f in fns if f.endswith(".prc")]
            if out:
                break
    return sorted(out)


def selftest():
    import shutil
    import tempfile
    for k, v in HASH_VECTORS.items():
        assert bkdr131(k) == v, (k, hex(bkdr131(k)))
    for k, v in DJB2X_VECTORS.items():
        assert djb2x(k) == v, (k, hex(djb2x(k)))
    st = build_strings({"app_name": "Calculator", "error": "Error"})
    assert parse_strings(st) == [(0x09DE11BD, "Error"), (0x6A3D743C, "Calculator")]
    # synthetic build round trip
    demo = build_prc({"app.js": b"JRRY" + b"\0" * 17, "app.json": b"{}", "images/a.png": b"PGF\0xyz",
                      "values/strings.bin": st},
                     per_locale={"en-US": {"values/strings.bin": build_strings({"app_name": "Calc"})}})
    info = parse_prc(demo)
    assert [L["name"] for L in info["locales"]] == ["default", "en-US", "th-TH"]
    tmp = tempfile.mkdtemp(prefix="prc_selftest_")
    try:
        p = os.path.join(tmp, "demo.prc")
        open(p, "wb").write(demo)
        unpack(p, os.path.join(tmp, "demo"))
        assert pack(os.path.join(tmp, "demo")) == demo
        print("selftest: hash vectors OK, synthetic build/unpack/pack OK")
        samples = _sample_paths()
        if not samples:
            print("selftest: no pulled .prc samples found (set PRC_SAMPLES) - skipped round trip")
        for s in samples:
            data = open(s, "rb").read()
            od = os.path.join(tmp, "u_%d" % len(data))
            man = unpack(s, od)
            assert pack(od) == data, "round trip failed: " + s
            assert rebuild_from_container(data) == data, "convention rebuild failed: " + s
            viol = check_conventions(data)
            assert not viol, (s, viol[:5])
            tot = len(man["locales"][man["table_order"][0]]["entries"])
            kn = sum(1 for e in man["locales"][man["table_order"][0]]["entries"] if e["name"])
            print("selftest: %-60s %8d B  round-trip OK  conventions OK  names %d/%d" % (s, len(data), kn, tot))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("selftest: PASS")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "--selftest":
        return selftest()
    if cmd == "list" and len(argv) == 2:
        cmd_list(argv[1])
    elif cmd == "unpack" and len(argv) == 3:
        m = unpack(argv[1], argv[2])
        print("unpacked %d blobs to %s (names known %d)" % (len(m["blobs"]), argv[2],
                                                           sum(1 for b in m["blobs"] if b["name"])))
    elif cmd == "pack" and len(argv) == 3:
        d = pack(argv[1], argv[2])
        print("wrote %s (%d bytes)" % (argv[2], len(d)))
    elif cmd == "build" and len(argv) == 3:
        d = build_from_dir(argv[2])
        open(argv[1], "wb").write(d)
        print("wrote %s (%d bytes)" % (argv[1], len(d)))
    elif cmd == "snapinfo" and len(argv) == 2:
        cmd_snapinfo(argv[1])
    elif cmd == "hash" and len(argv) >= 2:
        for n in argv[1:]:
            print("%08x  %s" % (bkdr131(n), n))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

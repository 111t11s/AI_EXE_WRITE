CREATE USER 'aitxt_remote'@'%'
  IDENTIFIED BY '1c7db05fef55a2ac3636939fa9ba933d65316bb6f798bb9a'
  REQUIRE SSL;

GRANT SELECT, SHOW VIEW ON AI_TEXT.* TO 'aitxt_remote'@'%';

EXIT;

# 拉取指令
sudo git -C /opt/aitxt pull --ff-only origin master
# 重启后端
sudo systemctl restart aitxt
# 模型中转
https://qunaapi.com/sign-up?aff=suVv
后续可做（按价值排序，都还没做）：

体检报告导出 / 历史对比（现在只在页面看一次，刷新即失）
偏好可编辑面板（目前只能在向导里被动预填，没有手动编辑入口）
事实词典自动冲突检测（现在只查"自报字数"，没比对跨章数值矛盾）
Android 同步（mobile/www 落后于 frontend/，需 sync:android）
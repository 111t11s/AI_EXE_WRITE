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

cd /opt/aitxt
sudo mysqldump --default-character-set=utf8mb4 AI_TEXT > ~/backup-before-creation-workshop-$(date +%F-%H%M).sql

# 若上一轮还没执行过 volume_ratio，先补这一列
sudo mysql --default-character-set=utf8mb4 AI_TEXT -e "SHOW COLUMNS FROM novel_project LIKE 'volume_ratio';"
# 上面为空时执行：
sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/volume-ratio.sql

# 创作工作台两张表
sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/creation-plans.sql

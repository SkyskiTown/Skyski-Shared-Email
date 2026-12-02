HTML 邮件信纸 (v0.9.6)

部署前请先阅读 安装前提与环境依赖 (README-Requirements.md). 

打开新建邮件或回复邮件中的邮件模板, 选择新建模板, 勾选“使用 HTML 邮件信纸”. 可设置背景颜色, 背景图片, 正文底色, 文字颜色, 强调颜色, 字号, 字体, 页眉和页脚, 以及页眉图片. 两处图片分别支持 PNG/JPEG, 单张不超过 180 KiB, 长宽不超过 1600 像素, 不加载外部图片. 选择模板后正文插入而非覆盖, 保留原回复主题和收件人. 信纸数据随草稿版本保存, 修改已审核信纸需要重新审核. 

发送时生成 multipart/alternative 邮件, 包含纯文本和 HTML; 图片使用 CID 内嵌, Outlook 大附件流程的 MIME 草稿重建保留 HTML 与内嵌图片. 接收端可能屏蔽背景图片, 背景颜色为备用. 未完成真实 Gmail/Outlook 收发及不同客户端的显示兼容性测试. 当前仅支持固定信纸结构, 不支持任意 HTML 源码, 自由排版或正文任意位置插入图片. 该功能已包含在 v0.9.5 中. 

实际运行截图

以下为 v0.9.6 实际程序运行截图, 采用 Chromium, FastAPI 和临时 SQLite 测试数据库. 邮件, 账号与附件均为测试数据, 不是系统安装过程截图, 未连接真实邮箱. 

邮件信纸选择及预览

图片: 邮件信纸选择及预览 (docs/screenshots/stationery-01-stationery-template.png)

信纸设计器

图片: 信纸设计器 (docs/screenshots/stationery-02-stationery-designer.png)

新建邮件应用信纸

图片: 新建邮件应用信纸 (docs/screenshots/stationery-03-compose-stationery.png)

回复邮件应用信纸

图片: 回复邮件应用信纸 (docs/screenshots/stationery-04-reply-stationery.png)

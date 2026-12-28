# 图片、报告与文件安全

轻图在本机处理数据。请保留原图备份，并使用受信任的输入和单独的输出目录。同步盘、系统备份及第三方查看器可能另行传输文件。

## 在运行前

- 只从可核实的源码或[项目发布页](https://github.com/passionworkeer/qingtu-image-compressor/releases)获取程序。旧版本的文件保护行为可能不同，尤其是 JSON 报告路径。不要用原图路径测试覆盖保护。
- 避免以管理员身份处理外部文件。程序按帧检查像素上限，多帧文件仍可能占用大量内存、磁盘或时间。未知文件请在隔离环境限量处理。
- 将 `--output-dir` 和 `--result-json` 放在源目录之外，选择其他用户不能更改的真实目录。不要让多个批次共享同一报告名。程序检查已存在文件的结构、链接及文件标识，这些检查不能替代目录访问控制。
- 预留原样复制、多帧图和临时文件所需空间。断电、取消和设备拔出可能留下部分输出，先核对 CSV 再决定是否重跑。

## 在发送前

已达标和保留未压缩的文件可能带有 GPS、拍摄设备、时间和嵌入缩略图。压缩不能代替脱敏。CSV、JSON、终端输出和截图也可能暴露姓名、路径或项目名称。只分享核对过的副本。

## 发现异常写入或隐私问题

立即暂停该批次，保留备份和经脱敏的证据。记录版本、平台、输入输出目录关系、预期与实际结果。请用合成图片复现，避免在唯一原件上重试。

如仓库 Security 页面提供私密漏洞报告入口，请使用该入口。否则先通过已核实的维护者私密渠道联系，或只公开询问可用的私密渠道。请勿将原始隐私材料、敏感路径或可直接造成损害的复现附件发布在公开 Issue 或 PR 中。

**For English readers.** Keep backups and use a separate, trusted output directory. Copies can retain GPS metadata. Reports may reveal private paths. Stop processing if originals change. Share only a synthetic example through a verified private channel, using GitHub private reporting if available.

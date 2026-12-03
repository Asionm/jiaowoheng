# Image2 分镜图生成记录

生成方式：内置图片生成工具，按用户要求以 Image2 分镜图制作；每个镜头单独调用，一共 12 张。无 CLI/API 密钥调用。人物、衣服与生活场景引用已经确认的网站案例图；有屏幕的镜头把对应软件原始截图作为图片输入，不仅依靠文字描述。

最终的完整提示词集、图片输入顺序与用途保存在 `shots.json` 的 `image_prompt`、`refs` 与 `reference_paths` 字段。镜头编号与 `frames/` 和 `video-prompts/` 一一对应。实际文件尺寸为 1672×941，接近 16:9；成片剪辑目标 1920×1080，按画幅轻微适配即可，不把关键帧描述成原生 1080p 导出。

| 镜头 | 主题                     | 人物/场景参考                                                      | 实际软件截图                   |
| ---- | ------------------------ | ------------------------------------------------------------------ | ------------------------------ |
| 01   | 今晚只有两小时           | campus-undergraduate.png                                           | 无屏幕生活镜头                 |
| 02   | 把空档和任务一起说清楚   | campus-undergraduate.png                                           | undergraduate-agent-plan.png   |
| 03   | 做完一件，看清剩下什么   | campus-undergraduate.png                                           | undergraduate-watch-course.png |
| 04   | 校园路上先接住想法       | campus-research-walking-v2.png                                     | research-task-brief.png        |
| 05   | 回到本机，核对后继续     | campus-research-walking-v2.png                                     | research-desktop-approval.png  |
| 06   | 出门后，抬腕核对待办     | campus-research-walking-v2.png, campus-research-watch-document.png | research-watch-document.png    |
| 07   | 看过具体改动，再完成     | campus-research-walking-v2.png                                     | research-readme-changes.png    |
| 08   | 备课时，还有临时的事     | campus-faculty-lesson.png                                          | 无屏幕生活镜头                 |
| 09   | 把备课与事务分开记       | campus-faculty-lesson.png                                          | faculty-web-calendar.png       |
| 10   | 交回来的，是具体文件目录 | campus-faculty-lesson.png                                          | faculty-materials-index.png    |
| 11   | 把注意力留给眼前这堂课   | campus-faculty-lesson.png                                          | 无屏幕生活镜头                 |
| 12   | 交我衡                   | 新背景                                                             | 无屏幕生活镜头                 |

生成原图保存在 frames/；内容校验与尺寸在 image-manifest.json。片尾的精确 Logo 与文字在 endcard.svg 中，叠加于第 12 镜头背景，不由视频模型重写。

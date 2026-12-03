# 每篇故事的界面内容

本轮按用户授权使用虚构案例数据，分别建立本地的本科生、研究生和教职工账号。只在本机演示库写入待办、健康、对话和桌面样例记录，生产账号与数据库没有写入这些内容。三个故事不共用内容截图。

手机、Web 和手表界面来自当前 Flutter 客户端的真实绘制层，以 3 倍像素导出 PNG；Windows 图使用当前信风渲染器和本地案例快照。对话及执行结果为按故事编写的数据，不表示调用了真实模型、桌面 CLI 或完成了手表硬件验收。

| 故事 | 文件（位于 assets） | 图中具体内容 |
| --- | --- | --- |
| 本科生 | undergraduate-agent-plan.png | 两小时空档、报告明天交、线代考试、小组展示；回复时间分配与报告任务候选 |
| 本科生 | undergraduate-planning-night.png | “今晚两小时”清单中的课程报告、第三章习题和周五讲稿 |
| 本科生 | undergraduate-watch-course.png | 报告完成后剩余的习题与小组展示待办 |
| 本科生 | undergraduate-health-day.png | 一餐估算 580–680 千卡、25 分钟快走、7 小时睡眠、自报压力与精力 |
| 研究生 | research-task-brief.png | “项目文档”清单里的整理说明文档任务、20 分钟与桌面执行入口 |
| 研究生 | research-desktop-approval.png | 实验室电脑、待批准的同名任务、D:/research/experiment-notes 授权目录 |
| 研究生 | research-execution-report.png | README 的 Python 环境、依赖、启动命令和目录用途报告 |
| 研究生 | research-readme-changes.png | README.md 展开的安装命令与 data/raw、src、reports 说明 |
| 研究生 | research-watch-document.png | 手表只显示同一项说明文档待办，不再混入小组展示 |
| 研究生 | campus-research-watch-document.png | 手表情景图用上述实际截图编辑屏幕内容，其余画面沿用 |
| 教职工 | faculty-agent-preparation.png | 第二章讲义、周五课程材料、教研讨论；讲义任务保存候选 |
| 教职工 | faculty-web-calendar.png | 备课与事务清单：讲义核对、课程资料目录、周四教研、周五提交 |
| 教职工 | faculty-materials-index.png | 展开课程资料索引，列出透视基础讲义、两点透视例题、空间构成作业 |
| 教职工 | faculty-day-timeline.png | 讲义与资料目录完成记录，以及 40 分钟专注 |
| 教职工 | faculty-watch-meeting.png | 周四教研讨论和周五课程说明材料，不与学生或研究生待办混用 |

正文的标题、描述和数字随截图同步修改。原始截图仍可点击查看；小屏界面使用紧凑展示，文档截图缩短空白区域。封面沿用用户已确认的三种不同场景。

本地采图入口、账号会话和设备令牌只保存在被忽略的 `.local/` 中，不进入 Git 或服务器发布。正式发布只上传已选静态图片与文章。

# 设计 token 预留

当前 H5 使用 apps/web/src/shared/styles/tokens.css，主色与背景对应 V8 原型。
健康、计划共用设计 token；后续多端需要时由当前功能的编码 Agent 抽取颜色、间距、字体并生成各端样式。
只有一个消费者时不额外引入构建工具；各业务不得再定义一套全局品牌色。

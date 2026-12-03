此插件运行在 Substance 3D Painter 11 以上版本，通过 NanoBanana 绘制贴图。

API 接口：https://grsai.com/zh

API eky 在设置界面填写即可

插件放置位置，将整个文件夹放到这个路径中：C:\Users\用户名\Documents\Adobe\Adobe Substance 3D Painter\python\plugins
 
可在此处查看视频（版本更新后界面有所不同）：https://www.bilibili.com/video/BV16YSDBiEnf/?spm_id_from=333.337.search-card.all.click&vd_source=5d4e2a4b952ec90f0469ef3efc7ea384

1.03版本更新 ：单视角增加参考图勾选框，选中参考图文件后截图，可根据参考图风格生成。

1.04版本更新 ： API key 在设置界面填写即可，增加了RunningHub平台API接口，修改截图比例，提升多视图精度。

1.05版本更新 ：增加右键将结果图转换法线，增加直接提示词生成模式。

1.06版本更新 ：参考图不在是拼接为一张，提升最终效果图精度，所有模式支持附带参考图。

1.07版本更新 ：UV模式参考图不再是拼接，走正常参考图方式，生成的UV图更加精细

1.08版本更新 ：修复某些模型截图时摄像机离得太远的问题

1.09版本更新 ：增加gpt-image-2模型，去掉一些不常用价格贵的模型

1.10版本更新 ：https://grsai.ai/  网站接口变更，代码接口更新，添加gpt-image-2-vip模型

1.11版本更新 ：单文件重构为多文件，旧数据不兼容，多视图改为单张逐个生成提升分辨率。

1.12版本更新 ：模型后面增加质量（quality）选项，按模型自动切换可选项（gpt-image-2.5 仅 auto；flare 支持 low/medium/high；sunburst 支持 low/medium/high/xhigh/max；nano-banana 系列不发送该参数）。

1.13版本更新 ：修复 UV贴图生成 里四视角拼图（uvguide_views_*.png）会把主体裁掉的问题。原因是旧逻辑把主体的暗部当成背景、且只保留最大的连通块。现在默认「只裁空白，主体完整保留」：只有和背景色几乎完全一致的外圈留白才会被裁掉，主体碰到画面边缘时整帧保留；四张视角的排列顺序也固定为正/后/左/右。设置界面可切换：只裁空白（推荐）／保留整帧／紧贴主体（旧行为）。

1.14版本更新 ：新增 gpt-image-2.6 / gpt-image-2.6-flare / gpt-image-2.6-sunburst 模型，按官方文档整理能力：gpt-image-2.6 支持比例或 1K 像素值；2.6-flare、2.6-sunburst 支持 1K/2K/4K 像素值。质量（quality）可选值随模型自动切换（2.6 仅 auto；2.6-flare、2.6-sunburst 支持 auto/low/medium/high）。

1.15版本更新 ：gpt-image-2.5 系列下线，模型列表只保留 gpt-image-2.6 / 2.6-flare / 2.6-sunburst。老设置和已保存的记录里的 2.5 型号（含更早的 gpt-image-2、gpt-image-2-vip）会自动迁移到对应的 2.6 型号，不用手动改。注意 2.6-sunburst 官方只支持 auto/low/medium/high，原先给 2.5-sunburst 用的 xhigh / max 会被自动回落到 medium。

1.16版本更新 ：新增「AI提示词」按钮，按当前模式和参考图用文本模型重写提示词，流式写入输入框。模型名可在设置里填写。

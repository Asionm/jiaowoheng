# 环境音原始素材

客户端内置处理后的 WAV，不在播放时访问网络。作者、来源与许可随应用打包在 [CREDITS.txt](../../apps/client/assets/sounds/CREDITS.txt)，并注册到 Flutter LicenseRegistry。

| 文件 | 原始来源 | 许可 |
| --- | --- | --- |
| rain.ogg | Ylmir，[Rain (loopable)](https://opengameart.org/content/rain-loopable) 的 Rain OGG.zip 内 1.ogg | CC0 1.0 |
| waves.mp3 | Luftrum，[Oceanwavescrushing #48412](https://freesound.org/people/Luftrum/sounds/48412/) 的公开 HQ 预览；[Commons 许可页](https://commons.wikimedia.org/wiki/File:Oceanwavescrushing.ogg) | CC BY 3.0 |
| stream.ogg | TwoWings，[Brook sound](https://commons.wikimedia.org/wiki/File:Brook_sound.ogg) 原文件 | CC BY 3.0 |

重建：安装 FFmpeg 后，在根目录运行 `python scripts/make_ambience.py`。脚本只读已提交的素材，截取、滤波、响度匹配、首尾交叉混合后输出；不会下载新版本或使用旧噪声合成覆盖录音。

界面音效用 `python scripts/make_sounds.py` 生成，使用独立音色和短包络，不依赖第三方素材。

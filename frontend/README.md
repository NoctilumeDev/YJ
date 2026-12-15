# 验迹卷宗阅读器

从仓库根目录执行下面的命令。TypeScript 仅用于开发，生成的 JS 随 Python 包一起交付。阅读静态卷宗时无需 Node、网络服务或第三方运行库。

```sh
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build
npm --prefix frontend test
```

编辑这里的 TypeScript，构建后一起提交 `src/yanji/inspection/web/` 下对应的 JS。脚本共享同一作用域，类型声明在 `model.d.ts`，拼接顺序由 `src/yanji/inspection/page.py` 指定。测试会从源码编译、核对发布的 JS，并检查数值原文的显示。

## 交互约束

- `toolbar.ts` 用一份顺序和隐藏项生成两处视图。任何改动都经过 `applyTabs`，在一次同步调用内更新顶栏和打开的清单。顶栏必须恰好等于按清单顺序取出的已勾选项。筛选和滚动不改变偏好，筛选后的排序只替换匹配位置。浏览器存储仅用于下次打开。
- `navigation.ts` 按标签实际宽度计算停靠位置。轻点移动一项，按住连续滑动，松开对齐。系统要求减少动态效果时保留逐项移动和按住连移，省去过渡。排序可拖动整项，触屏用六点手柄，键盘用 Alt + ↑ / ↓。
- 左侧两个标题都只有一个操作。点「轮次」在右侧列出当前范围的所有轮次，点「卷宗目录」打开工程目录。只有多轮任务和文件夹旁有小箭头，开合子项不创建访问记录。点多轮任务名查看该任务的全部轮次，单轮任务直接打开。
- `list=runs` 是卷宗内的轮次清单，只能用于工程、模块或任务。左右两侧都从同一批任务节点取验收轮次。点多轮任务名时，左侧保留原来的相邻任务和展开状态，右侧只列该任务的轮次。直接打开链接时按链接范围显示。清单不合并历史裁决，不自动选轮。
- `history.ts` 管理本页访问过的视图。返回要恢复查阅范围、展开项和滚动位置。不能退出宿主，也不能把不同任务的同号轮次合并。
- `checks.ts` 区分回复文件、收发两端和裁决采用的值。表格无法无损呈现时引导查原件，前端不重做裁决。

## 浏览器回归

Python 环境需能导入本次构建的验迹，并已安装 Playwright 和 Chromium。请给示例指定一个新目录。

```sh
python scripts/try_dossier.py --output order-review --lang zh
python casebook/cases/component-review/browser.py order-review
```

浏览器离线打开 `order-review/guide/index.html`，回读前后核对目录摘要。测试单独构造的长轮次列表只验证布局，不计入业务验收。

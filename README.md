# logseq-format-auditor

在 Logseq 中，两行属性既可能属于同一个块，也可能被误写成两个独立的子块。这个只读工具检查 Markdown 的块结构，给出需要复核的行号。它不会修改文件，也不会连接笔记应用。

## 对照两个样例

在仓库根目录使用 Python 3.10 或更新版本，无需安装依赖。

~~~sh
python -B -m logseq_format_auditor examples/clean.md
python -B -m logseq_format_auditor examples/review.md
python -B -m logseq_format_auditor --format sarif examples/clean.md examples/review.md
python -B -m unittest discover -s tests -v
~~~

[正常样例](examples/clean.md) 没有问题，第一条命令退出 0。[待检查样例](examples/review.md) 故意保留了四类问题，第二、三条命令会退出 1。若输入无法读取，程序退出 2，其他可读文件仍会检查。

| 起始行 | 诊断 | 如何复核 |
| --- | --- | --- |
| 1 | `raw_markdown_outside_block` | 看看标题是否应该写成块 |
| 2 | `split_property_run` | 检查第 2、3 行能否作为同一块的连续属性 |
| 4 | `raw_markdown_inside_block` | 查看第 4 行下的编号列表是否应改为子块 |
| 6 | `property_parent_with_children` | 第 6 行有子块，先确认它是否承担标题作用 |

另一个规则 `large_multiline_block` 标出过长的多行块。阈值默认 2,000 个字符，可用 `--large-block-chars` 调整。按属性续行书写的块、文件开头成对的元数据区和代码围栏有专门处理。

## 输出与范围

只接收明确列出的 UTF-8 Markdown 文件，每个最多 8 MiB。按参数顺序用 `input-1.md`、`input-2.md` 等代号定位，JSON 和 SARIF 均不包含原始路径、文件名或正文片段。JSON 的 `ok` 表示所有输入均读取成功，`files_with_issues` 记录有格式问题的文件数。

也可以在 Python 中调用 `from logseq_format_auditor import check_text`，用 `check_text("- red:: one\n- blue:: two")` 检查字符串。规则按行识别常见结构，无法判断作者意图，尤其要人工确认带子块的属性行。

## 许可

[MIT](LICENSE) 候选文本覆盖本目录的代码和合成样例，发布前需由权利人确认。

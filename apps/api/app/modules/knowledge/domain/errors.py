"""知识体系的领域异常。

领域层不依赖 Web 框架：这里只定义语义错误，HTTP 状态码由应用层映射。
"""

from __future__ import annotations


class KnowledgeError(ValueError):
    """知识域内的无效输入或不变式破坏。"""


class TaxonomyError(KnowledgeError):
    """本体文件结构非法。"""


class CorpusError(KnowledgeError):
    """语料（来源登记、断言条目、引文）不满足入库前提。"""


class RetrievalError(KnowledgeError):
    """检索不可用。知识库缺失时如实抛错，不回退到无依据生成。"""

"""Answer-generation prompts for the scientific-dss testbed (loaded inside the KAG virtualenv only).

KAG v0.8.0's English "refer_generator_prompt" ends its second worked example with a Chinese question answered
in Chinese, and Qwen3 follows that example: English questions came back in Chinese. KAG looks prompts up as
"<biz_scene>_<name>" and falls back to "default_<name>", so these classes are selected by setting the project's
biz_scene to "dss" (see kag_config.py) and nothing in KAG itself is changed. The citation format is KAG's own,
`<reference id="chunk:N_M"></reference>`, so that scripts/kag_query.py and kag_citations.py keep working.
"""
from typing import List

from kag.interface import PromptABC

LANGUAGE_RULE = "Write the answer in English, whatever language the task context or the references use."

REFER_TEMPLATE = (
    "You are a careful scientific information analyst.\n"
    "Answer the question using only the given references and the task process context.\n"
    "After each statement that relies on a reference, add a citation marker of exactly the form "
    '<reference id="chunk:1_2"></reference>, and use only ids that appear in the given references. '
    "Do not cite anything else and do not repeat the references.\n"
    "If the references do not answer the question, say so plainly and state what is missing.\n"
    + LANGUAGE_RULE + "\n"
    "\nExample:\n"
    "Task process context: To find the father-in-law, first find the spouse, then the spouse's father.\n"
    "Given references:\n"
    '[{"content": "John\'s wife is Mary", "document_name": "Introduction to John", "id": "chunk:1_1"},\n'
    ' {"content": "Mary\'s father is Robert", "document_name": "Introduction to John", "id": "chunk:1_2"}]\n'
    "Question: 'Who is John's father-in-law?'\n"
    'Answer: John\'s wife is Mary <reference id="chunk:1_1"></reference>, and Mary\'s father is Robert '
    '<reference id="chunk:1_2"></reference>. Therefore John\'s father-in-law is Robert.\n'
    "\nTask process context: '$content'\n"
    "Given references: '$ref'\n"
    "Question: '$query'\n"
)

WITHOUT_REFER_TEMPLATE = (
    "You are a careful scientific information analyst.\n"
    "Answer the question using only the task process context. If it does not answer the question, say so plainly.\n"
    + LANGUAGE_RULE + "\n"
    "\nTask process context: '$content'\n"
    "Question: '$query'\n"
)


class _DssPrompt(PromptABC):
    template_en = ""
    template_zh = ""  # KAG requires a template for the project language; this project only runs "en"

    def __init__(self, language: str = "", **kwargs):
        super().__init__(language=language, **kwargs)

    @property
    def template_variables(self) -> List[str]:
        return ["content", "query", "ref"]

    def parse_response(self, response: str, **kwargs):
        return response

    def is_json_format(self):
        return False


@PromptABC.register("dss_refer_generator_prompt")
class DssReferGeneratorPrompt(_DssPrompt):
    template_en = REFER_TEMPLATE
    template_zh = REFER_TEMPLATE


@PromptABC.register("dss_without_refer_generator_prompt")
class DssWithoutReferGeneratorPrompt(_DssPrompt):
    template_en = WITHOUT_REFER_TEMPLATE
    template_zh = WITHOUT_REFER_TEMPLATE

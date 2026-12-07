"""Safe Markdown and structured public samples for imported problem statements."""
import json
import re

from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin


def _imported_empty_emphasis(state, silent):
    """Keep spacing from empty HTML italic spans without exposing their delimiters."""
    start = state.pos
    if start and state.src[start - 1] == '*':
        return False
    match = re.match(r'\*(?!\*)([^\S\n]+)\*(?!\*)', state.src[start:state.posMax])
    if not match:
        return False
    if not silent:
        state.push('text', '', 0).content = match[1]
    state.pos = start + match.end()
    return True


def _imported_strong(state, silent):
    """Accept HTML-derived bold with inner spaces or Chinese punctuation beside words."""
    start = state.pos
    if not state.src.startswith('**', start) or (start and state.src[start - 1] == '*'):
        return False
    match = re.match(r'\*\*((?:\\.|\*[^\S\n]+\*|[^\n*\\])+?)\*\*', state.src[start:state.posMax])
    if not match:
        return False
    if not silent:
        if not match[1].strip():
            state.push('text', '', 0).content = match[1]
            state.pos = start + match.end()
            return True
        state.push('strong_open', 'strong', 1).markup = '**'
        children = []
        state.md.inline.parse(match[1].strip(), state.md, state.env, children)
        for child in children:
            child.level += state.level
        state.tokens.extend(children)
        state.push('strong_close', 'strong', -1).markup = '**'
    state.pos = start + match.end()
    return True


def statement_markdown():
    """Build the shared safe parser for problem rendering and example extraction."""
    renderer = MarkdownIt('commonmark', {'html': False, 'breaks': True})
    renderer.enable(['table', 'strikethrough'])
    renderer.use(dollarmath_plugin, allow_digits=True, allow_space=True)
    renderer.inline.ruler.before('emphasis', 'imported_strong', _imported_strong)
    renderer.inline.ruler.before('emphasis', 'imported_empty_emphasis', _imported_empty_emphasis)
    return renderer


def render_statement(text):
    """Render Markdown with inert raw HTML and escaped math for local KaTeX rendering."""
    return statement_markdown().render(text or '')


def _normalize_luogu_limits(statement):
    """Collapse duplicated numeric limits in previously imported Luogu metadata."""
    pattern = r'(?m)^(- (?:时间限制|内存限制)：)(\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)+)( (?:ms|MiB))$'
    def collapse(match):
        values = dict.fromkeys(match.group(2).split('-'))
        return match.group(1) + '-'.join(values) + match.group(3)
    return re.sub(pattern, collapse, statement or '')


def public_problem(row):
    """Expose statement and public examples without leaking hidden judge test cases."""
    result = {key: row[key] for key in ('id', 'title', 'statement', 'sample_input', 'sample_output', 'remote_problem_id')}
    keys = row.keys()
    result['remote_platform'] = row['remote_platform'] if 'remote_platform' in keys else 'luogu'
    result['source_info'] = json.loads(row['source_info']) if 'source_info' in keys else {}
    result['starter_codes'] = json.loads(row['starter_codes']) if 'starter_codes' in keys else {}
    if result['remote_problem_id'] and result['remote_platform'] == 'luogu':
        result['statement'] = _normalize_luogu_limits(result['statement'])
    result['samples'] = json.loads(row['samples'])
    if not result['samples'] and (row['sample_input'] or row['sample_output']):
        result['samples'] = [{'input': row['sample_input'], 'output': row['sample_output']}]
    if not result['samples'] and result['remote_platform'] == 'leetcode':
        from app.services.leetcode_catalog import examples
        result['samples'] = examples(result['statement'])
    result['statement_html'] = render_statement(result['statement'])
    return result

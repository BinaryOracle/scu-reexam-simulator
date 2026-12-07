"""Normalize public example typography to JSON without executing expressions or changing statements."""
import ast
import json
import re


def _json_literal(text):
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        value = ast.literal_eval(text)
        # JSON encoding rejects Python-only values, such as sets and byte strings.
        return json.loads(json.dumps(value, allow_nan=False))


def _arguments(text):
    pieces, start, depth, quote, escaped = [], 0, 0, '', False
    for pos, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == quote:
                quote = ''
            continue
        if char in ('"', "'"):
            quote = char
        elif char in '[{(':
            depth += 1
        elif char in ']})':
            depth -= 1
        elif depth == 0 and char in ',，\n':
            if text[start:pos].strip():
                pieces.append(text[start:pos].strip())
            start = pos + 1
    if quote or depth:
        raise ValueError('原题样例括号或引号不完整')
    if text[start:].strip():
        pieces.append(text[start:].strip())
    values = []
    for piece in pieces:
        match = re.match(r'^[A-Za-z_][A-Za-z0-9_]*\s*=\s*', piece)
        literal = piece[match.end():] if match else piece
        if literal.endswith('].'):
            literal = literal[:-1]
        # Nonbreaking spaces outside quoted strings are typographic indentation.
        cleaned, quote, escaped = [], '', False
        for char in literal:
            if quote:
                cleaned.append(char)
                if escaped: escaped = False
                elif char == '\\': escaped = True
                elif char == quote: quote = ''
            else:
                if char in ('"', "'"): quote = char
                cleaned.append(' ' if char == '\xa0' else char)
        values.append(_json_literal(''.join(cleaned)))
    return '\n'.join(json.dumps(value, ensure_ascii=False) for value in values)


def normalize_examples(samples, metadata):
    """Keep valid examples verbatim and repair only non-JSON platform typography."""
    from app.services.coding_test_adapters import parse_arguments, UnsupportedCase
    result = []
    for sample in samples:
        item = dict(sample)
        try:
            parse_arguments(item['input'], metadata)
        except UnsupportedCase:
            result.append(item)
            continue
        except ValueError:
            try:
                normalized = _arguments(item['input'])
                parse_arguments(normalized, metadata)
                item['input'] = normalized
            except (ValueError, SyntaxError, TypeError, RecursionError):
                pass  # Specialized platform examples remain intact for its own judge.
        try:
            json.loads(item['output'])
        except ValueError:
            try:
                item['output'] = json.dumps(_json_literal(item['output']), ensure_ascii=False)
            except (ValueError, SyntaxError, TypeError, RecursionError):
                pass  # Pointer identity and in-place outputs are not scalar JSON results.
        result.append(item)
    return result

import ast, os, importlib.util

filepath = r'D:\TRAE\teae\backend\scripts\question_data.py'
parts_dir = r'D:\TRAE\teae\backend\scripts\parts'

parts = sorted([f for f in os.listdir(parts_dir) if f.endswith('.py')])
print(f'Found {len(parts)} domain files')

all_blocks = []
for pf in parts:
    full = os.path.join(parts_dir, pf)
    spec = importlib.util.spec_from_file_location('d', full)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    name = mod.DOMAIN_NAME
    qs = mod.QUESTIONS
    print(f'  {name}: {len(qs)} questions')
    
    block = f'    "{name}": [\n'
    for q in qs:
        parts_list = []
        for k, v in q.items():
            parts_list.append(f'"{k}": {repr(v)}')
        block += '        {' + ', '.join(parts_list) + '},\n'
    block += '    ],\n'
    all_blocks.append(block)

content = 'NEW_QUESTIONS = {\n' + '\n'.join(all_blocks) + '}'

try:
    ast.parse(content)
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    
    tree = ast.parse(content)
    domains = [n.value for n in tree.body[0].value.keys]
    total = sum(len(n.elts) if hasattr(n, 'elts') else 0 for n in tree.body[0].value.values)
    print(f'\nSUCCESS!')
    print(f'Domains ({len(domains)}): {domains}')
    print(f'Total questions: {total}')
    print(f'File size: {len(content.encode("utf-8")) / 1024:.1f} KB')
except SyntaxError as e:
    print(f'ERROR: {e.msg} at line {e.lineno}')

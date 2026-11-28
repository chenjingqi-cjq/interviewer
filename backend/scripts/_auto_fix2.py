import ast, os

parts_dir = r'D:\TRAE\teae\backend\scripts\parts'
files = [f for f in os.listdir(parts_dir) if f.endswith('.py')]

for pf in files:
    full = os.path.join(parts_dir, pf)
    with open(full, encoding='utf-8') as f:
        raw = f.read()
    
    # Count quotes and find issues
    # Strategy: try to parse, and if it fails, progressively replace problematic " with '
    content = raw
    
    while True:
        try:
            ast.parse(content)
            break  # Success!
        except SyntaxError as e:
            # Find the problematic line and replace all " that are NOT at boundaries
            lines = content.split('\n')
            err_line = e.lineno - 1
            if err_line >= len(lines):
                print(f'  {pf}: error at {e.lineno} but line out of range')
                break
            
            line = lines[err_line]
            # Replace ALL " in this line with ' EXCEPT the ones that are at field boundaries
            # Field boundaries look like: after {: , } [ ] \n before {: , } [ ] \n
            # Simple approach: replace every " with ' except when it's immediately after or before : or , or { or }
            new_line_chars = []
            prev = ''
            for i, c in enumerate(line):
                if c == '"':
                    next_c = line[i+1] if i+1 < len(line) else ''
                    # Check if this " is a field boundary quote
                    is_opening = prev in ':,[{'
                    is_closing = next_c in ':,]}\n'
                    if is_opening or is_closing:
                        new_line_chars.append(c)  # Keep it
                    else:
                        new_line_chars.append("'")  # Replace it
                else:
                    new_line_chars.append(c)
                prev = c
            lines[err_line] = ''.join(new_line_chars)
            content = '\n'.join(lines)
    
    # Save fixed version
    with open(full, 'w', encoding='utf-8') as f:
        f.write(content)
    
    try:
        ast.parse(content)
        print(f'  OK: {pf}')
    except SyntaxError as e:
        print(f'  BROKEN: {pf} - {e.msg} at {e.lineno}')

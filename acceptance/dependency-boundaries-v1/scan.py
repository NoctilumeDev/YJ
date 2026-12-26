"""Inventory source imports without importing the audited application."""
import argparse
import ast
import json
from pathlib import Path


def scan(root):
    source = root / 'src'
    paths = {'.'.join(p.relative_to(source).with_suffix('').parts).removesuffix('.__init__'): p
             for p in source.rglob('*.py') if 'data' not in p.relative_to(source).parts}
    edges = []
    dynamic = []
    for module, path in sorted(paths.items()):
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        package = module if path.name == '__init__.py' else module.rpartition('.')[0]
        for node in ast.walk(tree):
            targets = []
            if (isinstance(node, ast.Call) and node.args
                    and ast.unparse(node.func) in {'import_module', 'importlib.import_module'}):
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    targets = [arg.value]
                elif module == 'testlab.harness' and isinstance(arg, ast.JoinedStr):
                    domains = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                                   and any(isinstance(t, ast.Name) and t.id == 'DOMAINS' for t in n.targets))
                    targets = ['testlab.' + domain for domain in sorted(ast.literal_eval(domains))]
                else:
                    raise ValueError(f'Unclassified dynamic import at {module}:{node.lineno}')
                for target in targets:
                    dynamic.append(dict(source=module, target=target, line=node.lineno,
                                        expression=ast.unparse(node)))
                continue
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = ('.'.join(package.split('.')[:len(package.split('.')) - node.level + 1])
                          if node.level else '')
                base = '.'.join(x for x in (prefix, node.module) if x)
                targets = [base + '.' + a.name if base + '.' + a.name in paths else base for a in node.names]
            else:
                continue
            ancestors, parent = [], parents.get(node)
            while parent is not None:
                ancestors.append(type(parent).__name__)
                parent = parents.get(parent)
            for target in sorted(set(targets)):
                if target in paths:
                    edges.append(dict(source=module, target=target, line=node.lineno,
                        loading='call-time' if any(x in ancestors for x in ('FunctionDef', 'AsyncFunctionDef')) else 'module-time',
                        guarded='Try' in ancestors))
    return dict(modules=[dict(module=n, file=p.relative_to(root).as_posix()) for n,p in sorted(paths.items())],
                edges=edges, dynamic_imports=dynamic, module_count=len(paths),
                pair_count=len({(e['source'],e['target']) for e in edges}),
                note='Static inventory, not evidence of runtime authority or fault isolation.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    value = scan(args.source.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k:value[k] for k in ('module_count','pair_count')}))

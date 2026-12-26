"""Classify the complete static inventory; runtime claims are kept in the matrix.

This is an implementation map, not a replacement for the original architecture.
Run with --source and --output; inspect cross-component groups alongside tests.
"""
import argparse
import json
from pathlib import Path
from scan import scan

GROUPS = {
    'host': 'yanji.workflow yanji.store yanji.__main__',
    'authorization': 'yanji.permissions yanji.revision',
    'contract': 'yanji.contract yanji.method',
    'agent': 'yanji.agents yanji.peer',
    'evidence': 'yanji.command_adapter yanji.raw_bindings yanji.proof yanji.attempt_messages',
    'delivery': 'yanji.delivery',
    'channels': 'yanji.channels yanji.check_channels yanji.handoffs yanji.handoff_review yanji.trace',
    'reconciliation': 'yanji.reconcile yanji.attempt_review yanji.agent_review yanji.delivery_review yanji.authorization_review',
    'presentation': 'yanji.human yanji.reconciliation_text yanji.sample_text yanji.report_evidence yanji.report_summary',
    'public-data': 'yanji yanji.json_values yanji.exchange yanji.artifacts yanji.processes yanji.record_io yanji.records yanji.message_io yanji.delivery_format yanji.dossier_format yanji.cli_options',
    'optional-boundary': 'yanji.recording',
    'dossier': 'yanji.dossier',
    'mcp': 'yanji.mcp',
    'examples': 'yanji.examples yanji.method_examples',
    'language-down': 'yanji_language.down yanji_language.profile',
    'language-up': 'yanji_language.up',
    'language-entry': 'yanji_language yanji_language.__main__',
}
LOOKUP = {name: group for group, names in GROUPS.items() for name in names.split()}


def component(module):
    if module == 'veritrail' or module.startswith('veritrail.'):
        return 'frozen-M-and-runtime'
    if module == 'testlab' or module.startswith('testlab.'):
        return 'selected-local-checkers'
    if module == 'yanji.inspection' or module.startswith('yanji.inspection.'):
        return 'dossier-reader'
    return LOOKUP[module]  # A new module must be deliberately classified.


def role(source, target):
    a,b=component(source),component(target)
    if a==b:
        return 'internal', '同一职责内的实现依赖；以该组件局部实验核对。'
    if b in ('public-data','frozen-M-and-runtime'):
        return 'required-data-or-runtime', '确定性协议、数值、文件或 M 原语；按调用点验证真实输入，不能跳过。'
    if b=='optional-boundary':
        return 'host-guard', '宿主校验输入和记录路径。记录器初始化、写入或收尾失败只留下缺口。'
    if a=='delivery' and target=='yanji.trace':
        return 'observer', '检查请求编号是否复用由交付入口负责。记录器不可用时入口独立分配编号。'
    if a=='optional-boundary':
        return 'guarded-observation', '仅惰性加载可选记录操作；必需输入校验在边界之外。'
    if a in ('reconciliation','dossier','dossier-reader','presentation','mcp','language-up'):
        return 'read-or-present', '读取对应原件或生成所请求的视图；不能反向决定业务准入。'
    if b=='authorization':
        return 'actual-authority', '动作入口消费真实授权；失败阻止所属实际动作。'
    if b=='selected-local-checkers':
        return 'selected-checker', '只在明确选择相应本机检查器时加载和冻结。'
    return 'required-selected-operation', '所属命令/阶段明确选择的操作；故障范围由成对实验核对。'


def build(source):
    data=scan(source)
    for module in data['modules']:
        module['component']=component(module['module'])
    for edge in data['edges']:
        edge['source_component']=component(edge['source'])
        edge['target_component']=component(edge['target'])
        edge['relationship'],edge['review_basis']=role(edge['source'],edge['target'])
    for edge in data['dynamic_imports']:
        edge.update(source_component=component(edge['source']), target_component=component(edge['target']),
                    loading='call-time')
        edge['relationship'] = {
            'yanji.recording': 'guarded-observation',
            'yanji.workflow': 'selected-agent-compatibility-attribute',
            'testlab.harness': 'selected-checker',
        }[edge['source']]
    data['limitations']=['Classification is not a test verdict.',
        'A read dependency is not authority. Check the paired normal/failure matrix.',
        'Version inclusion and pre/post publication behavior require runtime evidence.']
    return data


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--source',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True); a=p.parse_args()
    d=build(a.source.resolve()); a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    for source,target in sorted({(r['source_component'],r['target_component']) for r in d['edges']
                                if r['source_component']!=r['target_component']}):
        names=sorted({r['source']+' -> '+r['target'] for r in d['edges']
                      if r['source_component']==source and r['target_component']==target})
        print(source+' -> '+target+': '+', '.join(names))

# Client subset, 2026-12-18. Retained routines are unchanged.
"""Static validation of public game programs."""
import ast
from functools import lru_cache
from .protocol import require, CoreError, MAX_INT, canonical

RUNTIME='nlvm-1'
SOURCE_LIMIT=16384
FUEL=100000
ITEMS=256
VALUE_BYTES=65536
NODES=(ast.Module,ast.FunctionDef,ast.arguments,ast.arg,ast.Return,ast.Assign,
       ast.AugAssign,ast.Expr,ast.If,ast.For,ast.Break,ast.Continue,ast.Pass,
       ast.Name,ast.Load,ast.Store,ast.Constant,ast.List,ast.Tuple,ast.Dict,
       ast.Subscript,ast.Slice,ast.BinOp,ast.UnaryOp,ast.BoolOp,ast.Compare,
       ast.IfExp,ast.Call,ast.Attribute,ast.Add,ast.Sub,ast.Mult,ast.FloorDiv,
       ast.Mod,ast.USub,ast.UAdd,ast.Not,ast.And,ast.Or,ast.Eq,ast.NotEq,
       ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.In,ast.NotIn,ast.Is,ast.IsNot)


def checked(value, depth=0, counter=None):
    counter=[0] if counter is None else counter
    counter[0]+=1
    require(depth<=16 and counter[0]<=4096,'GAME_VM_MEMORY')
    if value is None or type(value) is bool:return value
    if type(value) is int:require(-MAX_INT<=value<=MAX_INT,'GAME_VM_INTEGER')
    elif type(value) is str:
        size=len(value.encode('utf-8'));counter[0]+=size//32
        require(size<=16384 and counter[0]<=4096,'GAME_VM_MEMORY')
    elif type(value) in (list,tuple):
        require(len(value)<=ITEMS,'GAME_VM_MEMORY')
        for x in value:checked(x,depth+1,counter)
    elif type(value) is dict:
        require(len(value)<=ITEMS and all(type(k) is str and len(k)<=96 for k in value),'GAME_VM_MEMORY')
        for x in value.values():checked(x,depth+1,counter)
    else:raise CoreError('GAME_VM_VALUE')
    return value


@lru_cache(maxsize=64)
def compile_program(source):
    require(type(source) is str and len(source.encode('utf-8'))<=SOURCE_LIMIT,'GAME_MODULE_SOURCE')
    try:tree=ast.parse(source)
    except (SyntaxError,ValueError,RecursionError):raise CoreError('GAME_MODULE_SYNTAX') from None
    nodes=list(ast.walk(tree));require(len(nodes)<=6000,'GAME_MODULE_SOURCE')
    for n in nodes:
        require(type(n) in NODES,'GAME_MODULE_INSTRUCTION')
        if isinstance(n,(ast.Name,ast.arg)):
            name=n.id if isinstance(n,ast.Name) else n.arg
            require(len(name)<=64 and name.isascii() and not name.startswith('_'),'GAME_MODULE_NAME')
        if isinstance(n,ast.Attribute):require(n.attr in ('get','append'),'GAME_MODULE_INSTRUCTION')
        if isinstance(n,ast.Compare) and any(isinstance(op,(ast.Is,ast.IsNot)) for op in n.ops):
            require(all(isinstance(x,ast.Constant) and (x.value is None or type(x.value) is bool) for x in n.comparators),'GAME_MODULE_INSTRUCTION')
        if isinstance(n,ast.Call):require(not n.keywords and isinstance(n.func,(ast.Name,ast.Attribute)),'GAME_MODULE_INSTRUCTION')
        if isinstance(n,ast.Constant):checked(n.value)
        if isinstance(n,ast.Dict):require(all(k is not None for k in n.keys),'GAME_MODULE_INSTRUCTION')
        if isinstance(n,ast.FunctionDef):
            require(not n.decorator_list and not n.returns and not n.type_params and not n.args.defaults and not n.args.kw_defaults and not n.args.vararg and not n.args.kwarg and not n.args.kwonlyargs and not n.args.posonlyargs and len(n.args.args)<=12 and not n.name.startswith('_'),'GAME_MODULE_FUNCTION')
            require(all(x.annotation is None for x in n.args.args),'GAME_MODULE_FUNCTION')
        if isinstance(n,(ast.Assign,ast.AugAssign)):
            targets=n.targets if isinstance(n,ast.Assign) else [n.target]
            require(all(isinstance(x,(ast.Name,ast.Subscript)) for x in targets),'GAME_MODULE_INSTRUCTION')
        if isinstance(n,ast.For):require(isinstance(n.target,ast.Name) and not n.orelse,'GAME_MODULE_INSTRUCTION')
    require(all(isinstance(x,ast.FunctionDef) for x in tree.body),'GAME_MODULE_FUNCTION')
    require(sum(isinstance(x,ast.FunctionDef) for x in nodes)==len(tree.body),'GAME_MODULE_FUNCTION')
    funcs={x.name:x for x in tree.body};require(len(funcs)==len(tree.body) and {'init','quote','play'}<=set(funcs),'GAME_MODULE_FUNCTION')
    require(all(len(funcs[k].args.args)==1 for k in ('init','quote','play')),'GAME_MODULE_FUNCTION')
    return funcs

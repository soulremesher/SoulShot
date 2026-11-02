"""Run in Houdini Python Source Editor. Prints build and parameter schemas."""
import json
import hou

def run():
    report={'houdini':hou.applicationVersionString(),'nodes':{}}
    root=hou.node('/stage').createNode('subnet','SOULSHOT_DIAGNOSTICS')
    try:
        for name in ('switch','python','karmarenderproperties','usdrender_rop','copnet','topnet'):
            try:
                node=root.createNode(name)
                report['nodes'][name]={'type':node.type().name(),'category':node.type().category().name(),
                    'parameters':{p.name():p.parmTemplate().label() for p in node.parms()}}
                if name == 'copnet':
                    report['cop_category']=node.childTypeCategory().name()
                    for childtype in ('file','rop_image'):
                        child=node.createNode(childtype)
                        report['nodes'][childtype]={'parameters':{p.name():p.parmTemplate().label() for p in child.parms()}}
            except Exception as exc:
                report['nodes'][name]={'error':str(exc)}
    finally:
        root.destroy()
    print(json.dumps(report,indent=2))

run()

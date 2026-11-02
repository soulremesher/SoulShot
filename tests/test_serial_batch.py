"""Serial queue ordering, omission, identity preservation and failure safety."""
import unittest
from dataclasses import replace
from unittest.mock import patch
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h,batch
from soulshot.model import Shot,shot_sort_key

class SerialBatchTests(unittest.TestCase):
    def setUp(self):
        f=FlatGraphTests();f.setUp();self.addCleanup(f.doCleanups);self.root=f.create();self.stage=f.stage
        for name in ('Shot_10_A','Shot_02_B','Shot_02_A'):h.add_shot(self.root,Shot(name=name))
        self.tops=h.tagged(self.root,'topnet')
    def ordered(self):return sorted(h.load(self.root).shots,key=shot_sort_key)
    def chain(self,final=None):
        node=final or h.tagged(self.root,'all_shots');chain=[];seen=set()
        while any(node.inputs()):
            inputs=[v for v in node.inputs() if v is not None];self.assertEqual(len(inputs),1)
            node=inputs[0];self.assertNotIn(node,seen);seen.add(node);
            if not (node.userData(h.ROLE) or '').startswith(('batch_continue:','history_continue:')):chain.append(node)
        return list(reversed(chain))
    def names(self):return [n.name() for n in self.chain()]
    def test_mixed_flags_use_shot_list_order_and_only_enabled_nodes(self):
        p=h.load(self.root);shots=sorted(p.shots,key=shot_sort_key)
        for shot,r,c in zip(shots,(True,False,False,True),(True,True,False,False)):
            shot.render_enabled=r;shot.comp_enabled=c
        p.shots.reverse();h.save(self.root,p);batch.rebuild(self.root)
        self.assertEqual(self.names(),['Shot_01_A_RENDER','Shot_01_A_COMP','Shot_02_A_COMP','Shot_10_A_RENDER'])
        self.assertEqual(sum(n.kind=='ropfetch' for n in self.tops.children()),4)
        self.assertFalse(any((n.userData(h.ROLE) or '').startswith('queue:') for n in self.tops.children()))
        chain=self.chain();self.assertEqual([n.position()[0] for n in chain],[4]*4)
        self.assertEqual([n.position()[1] for n in chain],[0,-3,-9,-15])
    def test_checkboxes_reconnect_and_rename_reorders_without_replacing_other_tasks(self):
        first,second,third,last=self.ordered()
        before=h.tagged(self.root,'batch_render:'+second.id)
        h.set_queue_flags(self.root,[first.id],'comp_enabled',True)
        self.assertEqual(self.names()[:3],['Shot_01_A_RENDER','Shot_01_A_COMP','Shot_02_A_RENDER'])
        h.set_queue_flags(self.root,[first.id],'render_enabled',False)
        self.assertEqual(self.names()[:2],['Shot_01_A_COMP','Shot_02_A_RENDER'])
        self.assertIs(h.tagged(self.root,'batch_render:'+second.id),before)
        h.update_shot(self.root,replace(last,name='Shot_00_A'))
        self.assertEqual(self.names()[0],'Shot_00_A_RENDER')
        nodes=set(self.tops.children());positions={n:n.position() for n in nodes};wires={n:n.inputs() for n in nodes}
        batch.organize(self.root);batch.organize(self.root)
        self.assertEqual(set(self.tops.children()),nodes);self.assertEqual({n:n.position() for n in nodes},positions)
        self.assertEqual({n:n.inputs() for n in nodes},wires)
    def test_all_off_and_comp_only_do_not_leave_render_fetches(self):
        h.set_queue_flags(self.root,None,'render_enabled',False)
        self.assertEqual(self.chain(),[]);self.assertTrue(any(n.kind=='ropfetch' for n in self.tops.children()))
        shot=self.ordered()[1];h.set_queue_flags(self.root,[shot.id],'comp_enabled',True)
        self.assertEqual(self.names(),[shot.name+'_COMP'])
        self.assertEqual(len([n for n in self.chain() if n.kind=='ropfetch']),1)
    def test_creation_failure_rolls_back_bulk_flags_and_existing_wires(self):
        data=self.root.userData(h.DATA);before=set(self.tops.children());wires={n:n.inputs() for n in before}
        original=batch.create_task;calls=[]
        def fail(*args,**kwargs):
            calls.append(1)
            if len(calls)==2:raise RuntimeError('second creation failed')
            return original(*args,**kwargs)
        with patch.object(batch,'create_task',side_effect=fail):
            with self.assertRaisesRegex(RuntimeError,'second creation'):h.set_queue_flags(self.root,None,'comp_enabled',True)
        self.assertEqual(self.root.userData(h.DATA),data);self.assertEqual(set(self.tops.children()),before)
        self.assertEqual({n:n.inputs() for n in before},wires)
    def test_custom_consumer_blocks_deletion_and_restores_flags(self):
        shot=self.ordered()[0];node=h.tagged(self.root,'batch_render:'+shot.id)
        custom=self.tops.createNode('null','ARTIST');custom.setInput(0,node)
        data=self.root.userData(h.DATA);before=set(self.tops.children())
        h.set_queue_flags(self.root,[shot.id],'render_enabled',False)
        self.assertEqual(set(self.tops.children()),before)
        self.assertNotIn(node,self.chain())
        self.assertEqual(custom.inputs(),(node,))
    def test_historical_build_is_serial_and_not_rewired_by_live_flags(self):
        h.set_queue_flags(self.root,None,'comp_enabled',True)
        history,_=batch.build(self.root,None,'both');chain=self.chain(history)
        self.assertEqual([n.name().split('_RENDER')[0].split('_COMP')[0] for n in chain],
                         [s.name for s in self.ordered() for _ in (0,1)])
        preserved={n:n.inputs() for n in batch.history_nodes(self.tops)}
        h.set_queue_flags(self.root,None,'render_enabled',False);batch.rebuild(self.root)
        self.assertTrue(set(preserved).issubset(set(self.tops.children())))
        self.assertEqual({n:n.inputs() for n in preserved},preserved)

    def test_ui_checkbox_edit_clears_stale_scope_and_processing_mode(self):
        first,second,*_=self.ordered()
        h.set_batch_enabled(self.root,first.id,False,True)
        batch.rebuild(self.root,[first.id],'comp')
        h.set_queue_flags(self.root,[second.id],'comp_enabled',True)
        self.assertIn(second.name+'_RENDER',self.names());self.assertIn(second.name+'_COMP',self.names())
        self.assertEqual(self.tops.userData('soulshot.queue_scope'),'null')
        self.assertEqual(self.tops.userData('soulshot.queue_mode'),'both')
    def test_partial_task_creation_failure_leaves_no_orphan(self):
        before=set(self.tops.children());data=self.root.userData(h.DATA);original=batch.create_task
        def fail(*args,**kwargs):original(*args,**kwargs);raise RuntimeError('failed after node creation')
        with patch.object(batch,'create_task',side_effect=fail):
            with self.assertRaises(RuntimeError):h.set_queue_flags(self.root,None,'comp_enabled',True)
        self.assertEqual(set(self.tops.children()),before);self.assertEqual(self.root.userData(h.DATA),data)
    def test_late_add_shot_failure_restores_previous_chain(self):
        before=self.names();data=self.root.userData(h.DATA)
        with patch.object(h,'activate',side_effect=RuntimeError('late failure')):
            with self.assertRaises(RuntimeError):h.add_shot(self.root,Shot(name='Shot_01_B'))
        self.assertEqual(self.root.userData(h.DATA),data);self.assertEqual(self.names(),before)

    def test_completion_boundaries_are_owned_static_and_reused(self):
        batch.rebuild(self.root)
        gates=[n for n in self.tops.children() if (n.userData(h.ROLE) or '').startswith(('batch_continue:','history_continue:'))]
        self.assertEqual(len(gates),4)
        for gate in gates:
            self.assertEqual(gate.kind,'pythonprocessor')
            self.assertEqual(gate.parm('clearfailures').eval(),1)
            self.assertEqual(len([n for n in gate.inputs() if n]),1)
        batch.organize(self.root)
        self.assertTrue(all(n in self.tops.children() for n in gates))

    def test_old_direct_queue_upgrades_without_replacing_tasks(self):
        tasks=self.chain();final=h.tagged(self.root,'all_shots')
        for node in tuple(self.tops.children()):
            if (node.userData(h.ROLE) or '').startswith('batch_continue:'):node.destroy()
        for index,node in enumerate(tasks):batch._set_inputs(node,[] if index==0 else [tasks[index-1]])
        batch._set_inputs(final,[tasks[-1]])
        batch.organize(self.root)
        self.assertEqual(self.chain(),tasks)
        gates=[n for n in self.tops.children() if (n.userData(h.ROLE) or '').startswith('batch_continue:')]
        self.assertEqual(len(gates),4)
        batch.organize(self.root)
        self.assertTrue(all(n in self.tops.children() for n in gates))

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(SerialBatchTests)

"""Batch worker range and lightweight PDG status regressions."""
import unittest
from unittest.mock import Mock
from types import SimpleNamespace
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h,batch

class BatchProgressTests(unittest.TestCase):
    def test_all_batch_tasks_use_target_rop_configuration(self):
        f=FlatGraphTests();f.setUp();self.addCleanup(f.doCleanups)
        root=f.create();project=h.load(root);shot=project.shots[0]
        shot.start=101;shot.duration=4;shot.handles_before=2;shot.handles_after=3;h.save(root,project)
        tops=h.tagged(root,'topnet')
        for kind,expected in (('render',(99,107,1)),('comp',(99,107,1)),('preview',(101,104,1))):
            node=batch.create_task(root,shot,kind,tops,'$HIP/snapshot.hip')
            self.assertEqual(node.parm('singletask').value,1)
            self.assertEqual(node.parm('framegeneration').value,'ROP Node Configuration')
            self.assertNotIn('range',node.params)
    def queue(self,states,running):
        queue=Mock();nodes=[]
        for index,state in enumerate(states):
            node=Mock();node.name.return_value='Shot_'+str(index)+'_RENDER';node.userData.return_value='batch_render:shot'+str(index)
            node.getPDGNode.return_value=SimpleNamespace(workItems=[SimpleNamespace(state='workItemState.'+state,logURI='file:C:/logs/job'+str(index)+'.log')])
            nodes.append(node)
        for i,node in enumerate(nodes):node.inputs.return_value=(nodes[i-1],) if i else ()
        queue.inputs.return_value=(nodes[-1],) if nodes else ()
        queue.parent.return_value.children.return_value=list(reversed(nodes))
        queue.getPDGNode.return_value=SimpleNamespace(context=SimpleNamespace(cooking=running,canceling=False))
        return queue
    def test_running_summary_identifies_actual_worker_and_log(self):
        text,running=batch.progress(self.queue(['Scheduled','Cooking','CookedSuccess'],True))
        self.assertTrue(running);self.assertIn('1 running, 1 waiting, 1 finished',text)
        self.assertIn('Shot_1_RENDER',text);self.assertIn('\nLog: file:C:/logs/job1.log',text)
    def test_failure_and_cancelled_are_not_reported_as_success(self):
        text,running=batch.progress(self.queue(['CookedFail'],False))
        self.assertFalse(running);self.assertIn('Final failed',text);self.assertIn('1 failed',text)
        text,running=batch.progress(self.queue(['CookedCancel'],False))
        self.assertFalse(running);self.assertIn('Final cancelled',text)
    def test_generation_and_completion(self):
        text,running=batch.progress(self.queue([],True));self.assertTrue(running);self.assertIn('generating',text)
        text,running=batch.progress(self.queue(['CookedSuccess','CookedCache'],False))
        self.assertFalse(running);self.assertIn('Final finished',text);self.assertIn('2 finished',text)
        text,running=batch.progress(self.queue(['Scheduled'],False))
        self.assertFalse(running);self.assertIn('incomplete',text)

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(BatchProgressTests)

import io
import json
from pathlib import Path
import pytest
from krx_rs_monitor.publication import already_archived, archived_files_complete, archive_needs_deploy, public_matches

def archive(tmp_path):
    meta={'status':'success','as_of':'2026-12-24','settings':{'top':40},
          'activity':{'limit_up':2},'turnover_displayed':40}
    for name in ['index.html','ranked-2026-12-24.csv','top40-2026-12-24.csv',
                 'turnover40-2026-12-24.csv','limit-up-2026-12-24.csv','volume10m-2026-12-24.csv']:
        (tmp_path/name).write_text('fixture')
    (tmp_path/'latest.json').write_text(json.dumps(meta))
    return meta

def test_already_archived_rejects_invalid_claims():
    assert already_archived({'status':'success','as_of':'2026-12-24'},'2026-12-24')
    assert not already_archived({'status':'success','as_of':'not-date'},'2026-12-24')
    assert not already_archived({'status':'failed','as_of':'2026-12-24'},'2026-12-24')

def test_backup_avoids_redeploy_of_identical_snapshot(tmp_path):
    m=archive(tmp_path)
    assert archived_files_complete(tmp_path,m)
    assert not archive_needs_deploy(tmp_path,opener=lambda *a,**k:io.BytesIO(json.dumps(m).encode()))

def test_backup_recovers_pages_without_collection_if_old_or_down(tmp_path):
    m=archive(tmp_path)
    assert archive_needs_deploy(tmp_path,opener=lambda *a,**k:io.BytesIO(json.dumps({**m,'as_of':'2026-12-23'}).encode()))
    def offline(*a,**k): raise OSError('offline')
    assert archive_needs_deploy(tmp_path,opener=offline)

def test_incomplete_archive_not_republished(tmp_path):
    m=archive(tmp_path)
    (tmp_path/'ranked-2026-12-24.csv').unlink()
    assert not archived_files_complete(tmp_path,m)
    with pytest.raises(ValueError,match='incomplete'):
        archive_needs_deploy(tmp_path)

def test_workflow_checks_out_main_and_never_rebases_generated_docs():
    text=(Path(__file__).resolve().parents[1]/'.github/workflows/monitor.yml').read_text()
    assert 'ref: main' in text
    assert 'git pull --rebase' not in text
    assert 'git push origin HEAD:main' in text
    assert 'steps.ready.outputs.write' in text
    assert "name: Build daily limit-up and high-volume lists\n        if: steps.date.outputs.collect == 'true'" in text
    assert 'krx_rs_monitor.sectors --source docs' not in text

@pytest.mark.parametrize('needed',[True,False])
def test_duplicate_build_step_never_writes_or_recollects(tmp_path, needed):
    import os, shutil, subprocess, textwrap
    bash=shutil.which('bash')
    if not bash:
        pytest.skip('Workflow uses Bash')
    text=(Path(__file__).resolve().parents[1]/'.github/workflows/monitor.yml').read_text()
    code=text.split('      - name: Build dashboard\n')[1].split('      - name: Keep latest dashboard')[0].split('        run: |\n')[1]
    code=textwrap.dedent(code).replace('${{ steps.date.outputs.reuse }}','true').replace('${{ github.event_name }}','schedule')
    # Mock only the public metadata comparison; unexpected collector or
    # dashboard commands fail rather than touch real data.
    binpath=tmp_path/'bin';binpath.mkdir()
    python=binpath/'python';python.write_text('#!/bin/sh\nif [ "$1 $2" != "-m krx_rs_monitor.publication" ]; then exit 99; fi\necho '+str(needed).lower()+'\n')
    python.chmod(0o755)
    output=tmp_path/'output-vars';summary=tmp_path/'summary'
    env={**os.environ,'PATH':str(binpath)+os.pathsep+os.environ['PATH'],'GITHUB_OUTPUT':str(output),'GITHUB_STEP_SUMMARY':str(summary)}
    subprocess.run([bash,'-e','-c',code],cwd=tmp_path,env=env,check=True)
    assert output.read_text().splitlines()==['publish='+str(needed).lower(),'write=false']
    assert not (tmp_path/'output').exists()

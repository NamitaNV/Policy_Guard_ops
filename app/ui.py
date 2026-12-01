"""Minimal same-auth UI. The browser only calls the documented API."""

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PolicyGuard Ops</title>
<style>
 body{font:15px system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#14213d}
 h1{font-size:1.5rem} label{display:block;margin:.8rem 0 .2rem;font-weight:600}
 input,textarea,button{font:inherit;padding:.5rem;border:1px solid #b8c2cc;border-radius:4px}
 input,textarea{width:100%;box-sizing:border-box} button{background:#0b6e4f;color:#fff;border:0;cursor:pointer;margin-top:.6rem}
 pre{background:#f3f6f9;padding:.8rem;overflow:auto;border-radius:4px}
 .card{border:1px solid #d8e0e8;border-radius:6px;padding:1rem;margin-top:1rem}
 .muted{color:#5b6b7b} .bad{color:#a4161a} .ok{color:#0b6e4f}
</style>
</head>
<body>
<h1>PolicyGuard Ops</h1>
<p class="muted">Tenant comes from the bearer token. Reviewer role is required to approve.</p>
<label>Bearer token</label><input id="token" placeholder="atlas-reviewer-key" autocomplete="off">
<div class="card">
 <label>Request ID</label><input id="rid" placeholder="client-unique-01">
 <label>Message</label><textarea id="message" rows="3" placeholder="Please check my held payout."></textarea>
 <label>Payment ID (optional)</label><input id="pid" placeholder="pay_held">
 <button onclick="submitRun()">Submit request</button>
</div>
<div class="card"><label>Or load an existing run ID</label>
 <input id="lookup"><button onclick="loadRun(document.getElementById('lookup').value)">Load run</button>
</div>
<div id="out"></div>
<script>
const $=id=>document.getElementById(id);
const hdr=()=>({'Content-Type':'application/json','Authorization':'Bearer '+$('token').value.trim()});
async function api(path,method='GET',body){
  const r=await fetch(path,{method,headers:hdr(),body:body?JSON.stringify(body):undefined});
  const j=await r.json().catch(()=>({})); if(!r.ok) throw new Error(r.status+': '+(j.error||''));
  return j;
}
async function submitRun(){
  try{
    const body={request_id:$('rid').value.trim(),message:$('message').value};
    if($('pid').value.trim()) body.payment_id=$('pid').value.trim();
    const c=await api('/v1/runs','POST',body); $('lookup').value=c.run_id; setTimeout(()=>loadRun(c.run_id),400);
  }catch(e){$('out').innerHTML='<p class="bad">'+e.message+'</p>'}
}
async function loadRun(id){
  if(!id)return;
  try{
    const r=await api('/v1/runs/'+encodeURIComponent(id));
    const t=await api('/v1/runs/'+encodeURIComponent(id)+'/trace');
    const res=r.result||{};
    const citations=(res.citations||[]).map(c=>'<li>'+c.document_id+' v'+c.version+': &ldquo;'+escapeHtml(c.quote)+'&rdquo;</li>').join('')||'<li class="muted">none</li>';
    let approve='';
    if(r.action&&r.action.status==='pending_approval'){
      approve='<p><button onclick="approveRun(\''+id+'\',\''+r.action.action_id+'\',\''+r.action.payload_hash+'\')">Approve exact proposal</button></p>';
    }
    $('out').innerHTML='<div class="card"><h2>'+escapeHtml(r.status)+'</h2>'+
      '<p><b>Answer:</b> '+escapeHtml(res.answer||'(pending)')+'</p>'+
      '<p><b>Route:</b> '+(res.route||'-')+' &nbsp; <b>Payment:</b> '+(res.payment_status||'-')+
      ' &nbsp; <b>Human needed:</b> '+(res.needs_human||false)+'</p>'+
      '<ul>'+citations+'</ul>'+
      '<p><b>Action:</b> '+(r.action?r.action.status+' / '+r.action.action_id:'none')+'</p>'+
      '<p><b>Receipt:</b> '+escapeHtml(JSON.stringify(r.action&&r.action.receipt||null))+'</p>'+approve+
      '<details><summary>Trace ('+t.events.length+' events)</summary><pre>'+escapeHtml(JSON.stringify(t.events,null,2))+'</pre></details></div>';
  }catch(e){$('out').innerHTML='<p class="bad">'+e.message+'</p>'}
}
async function approveRun(id,actionId,hash){
  try{
    await api('/v1/runs/'+encodeURIComponent(id)+'/approve','POST',{action_id:actionId,payload_hash:hash});
    setTimeout(()=>loadRun(id),400);
  }catch(e){$('out').innerHTML='<p class="bad">'+e.message+'</p>'}
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
</script>
</body></html>
"""

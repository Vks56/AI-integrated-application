async function startGeneration() {
  const prompt = document.getElementById('prompt').value.trim();
  const duration = document.getElementById('duration').value;
  const resolution = document.getElementById('resolution').value;
  const enhance = document.getElementById('enhance').checked;
  const status = document.getElementById('status');
  const videoEl = document.getElementById('video');
  const links = document.getElementById('links');
  if (!prompt) { status.textContent='Please enter a prompt.'; return; }
  status.textContent='Requesting generation…'; links.innerHTML=''; videoEl.removeAttribute('src'); videoEl.load();
  try {
    const res = await fetch('/api/start', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ prompt, duration, resolution, enhance_prompt: enhance }) });
    if (!res.ok) { const err = await res.json().catch(()=>({})); throw new Error(err.detail || ('HTTP '+res.status)); }
    const data = await res.json();
    if (data.status==='completed' && data.video_url) { status.textContent='Completed (demo).'; videoEl.src=data.video_url; videoEl.play().catch(()=>{}); links.innerHTML=`<p><a href='${data.video_url}' target='_blank' rel='noopener'>Open raw video</a></p>`; return; }
    const jobId = data.id; status.textContent='Queued…'; let attempts=0;
    const interval = setInterval(async ()=>{
      attempts++;
      try {
        const r = await fetch(`/api/status/${jobId}`); const s = await r.json();
        if (s.status==='completed' && s.video_url){ clearInterval(interval); status.textContent='Completed ✓'; videoEl.src=s.video_url; videoEl.play().catch(()=>{}); links.innerHTML=`<p><a href='${s.video_url}' target='_blank' rel='noopener'>Open raw video</a></p>`; }
        else if (s.status==='failed'){ clearInterval(interval); status.textContent='Failed: '+(s.error||'Unknown error.'); }
        else { status.textContent='Status: '+s.status+'…'; }
      } catch(e){ clearInterval(interval); status.textContent='Error while polling status: '+e.message; }
      if (attempts>100){ clearInterval(interval); status.textContent='Gave up waiting. Try a shorter prompt or duration.'; }
    }, 3000);
  } catch(e) { status.textContent='Error: '+e.message; }
}
document.getElementById('go').addEventListener('click', startGeneration);

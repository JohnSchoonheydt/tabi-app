// Login page (served without a login; kept out of the HTML so the CSP can forbid inline scripts).
f.onsubmit=async e=>{e.preventDefault();const r=await fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:p.value})});
if(r.ok)location.reload();else document.getElementById('e').textContent=(await r.json()).error||'Error'}

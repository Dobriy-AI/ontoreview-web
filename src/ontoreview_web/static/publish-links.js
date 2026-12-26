export function publishLinks(workspace,job,group) {
  function add(text, href, primary=false) {
    const link=document.createElement('a')
    link.textContent=text
    link.href=href
    link.className='or-button'+(primary?' primary':'')
    link.target='_blank'
    link.rel='noopener noreferrer'
    group.append(link)
  }
  const last=job.publication
  const label=last?.status==='live'?'Redeploy':last?'View deployment':'Publish to GitHub Pages'
  add(label,'/publish?'+new URLSearchParams({workspace,run:job.id}),true)
  if (last?.status==='live') {
    const [owner,name]=last.repository.split('/')
    const domain=owner.toLowerCase()+'.github.io'
    add('Open website ↗','https://'+domain+'/'+(domain===name.toLowerCase()?'':name+'/'))
  }
}

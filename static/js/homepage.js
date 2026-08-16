document.documentElement.classList.remove('no-js');

const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

if (window.lucide) lucide.createIcons();

// Mobile navigation
const mobileButton = document.querySelector('.mobile-menu');
const mobileDrawer = document.querySelector('.mobile-drawer');
const overlay = document.querySelector('.drawer-overlay');
const closeDrawer = () => {
  mobileDrawer?.classList.remove('open');
  overlay?.classList.remove('open');
  mobileButton?.setAttribute('aria-expanded','false');
  mobileDrawer?.setAttribute('aria-hidden','true');
};
mobileButton?.addEventListener('click',()=>{
  const open = !mobileDrawer.classList.contains('open');
  mobileDrawer.classList.toggle('open',open);
  overlay.classList.toggle('open',open);
  mobileButton.setAttribute('aria-expanded',String(open));
  mobileDrawer.setAttribute('aria-hidden',String(!open));
});
document.querySelector('.drawer-close')?.addEventListener('click',closeDrawer);
overlay?.addEventListener('click',closeDrawer);
mobileDrawer?.querySelectorAll('a').forEach(a=>a.addEventListener('click',closeDrawer));

// Flask handles authentication; JavaScript only controls the password visibility.
const password = document.getElementById('home-login-password');
document.querySelector('.password-toggle')?.addEventListener('click',(e)=>{
  password.type = password.type === 'password' ? 'text' : 'password';
  e.currentTarget.setAttribute('aria-label',password.type === 'password' ? 'Show password' : 'Hide password');
});

// Header state
const header = document.querySelector('.site-header');
const setHeader = () => header?.classList.toggle('scrolled',window.scrollY > 20);
setHeader(); window.addEventListener('scroll',setHeader,{passive:true});

if (!reduced && window.gsap && window.ScrollTrigger) {
  gsap.registerPlugin(ScrollTrigger);
  if (window.Flip) gsap.registerPlugin(Flip);

  // Lenis + ScrollTrigger
  if (window.Lenis) {
    const lenis = new Lenis({duration:1.05,smoothWheel:true,wheelMultiplier:.9,touchMultiplier:1.05});
    lenis.on('scroll',ScrollTrigger.update);
    gsap.ticker.add((time)=>lenis.raf(time*1000));
    gsap.ticker.lagSmoothing(0);
    document.querySelectorAll('a[href^="#"]').forEach(link=>{
      link.addEventListener('click',(e)=>{
        const target = document.querySelector(link.getAttribute('href'));
        if (!target) return;
        e.preventDefault();
        lenis.scrollTo(target,{offset:-30,duration:1.2});
      });
    });
  }

  // Progress line
  gsap.to('.page-progress span',{scaleX:1,ease:'none',scrollTrigger:{trigger:document.body,start:'top top',end:'bottom bottom',scrub:true}});

  // Hero headline and supporting content
  if (window.SplitType) {
    const heroSplit = new SplitType('#hero-title',{types:'lines'});
    gsap.from(heroSplit.lines,{yPercent:110,opacity:0,filter:'blur(8px)',duration:1,stagger:.11,ease:'power4.out',delay:.12});
  }
  gsap.from('.eyebrow',{y:18,opacity:0,duration:.6,ease:'power3.out',delay:.08});
  gsap.from('.hero-copy>p',{y:24,opacity:0,duration:.75,ease:'power3.out',delay:.42});
  gsap.from('.hero-actions>*',{y:28,opacity:0,duration:.7,stagger:.08,ease:'power3.out',delay:.54});
  gsap.from('.trust-rail span',{y:20,opacity:0,duration:.55,stagger:.06,ease:'power3.out',delay:.68});

  // Hero cards arrive from different directions, then float subtly.
  const heroTl = gsap.timeline({delay:.2});
  heroTl.from('.hero-card-a',{x:120,y:-100,rotate:6,opacity:0,scale:.9,filter:'blur(10px)',duration:1.05,ease:'power4.out'},0)
        .from('.hero-card-b',{x:-120,y:110,rotate:-7,opacity:0,scale:.9,filter:'blur(10px)',duration:1.05,ease:'power4.out'},.08)
        .from('.hero-card-c',{y:140,opacity:0,scale:.88,filter:'blur(10px)',duration:.95,ease:'power4.out'},.18)
        .from('.orbit',{scale:.5,opacity:0,duration:1.2,ease:'expo.out'},.05)
        .from('.orbit-dot',{scale:0,opacity:0,duration:.5,stagger:.1,ease:'back.out(1.5)'},.5);
  gsap.to('.hero-card-a',{y:'-=10',duration:3.2,repeat:-1,yoyo:true,ease:'sine.inOut'});
  gsap.to('.hero-card-b',{y:'+=12',duration:3.7,repeat:-1,yoyo:true,ease:'sine.inOut'});
  gsap.to('.hero-card-c',{y:'-=8',duration:2.9,repeat:-1,yoyo:true,ease:'sine.inOut'});
  gsap.to('.orbit-1',{rotate:360,duration:50,repeat:-1,ease:'none'});
  gsap.to('.orbit-2',{rotate:-360,duration:38,repeat:-1,ease:'none'});

  // Hero parallax on scroll
  gsap.to('.hero-copy',{y:-80,opacity:.15,ease:'none',scrollTrigger:{trigger:'.hero',start:'top top',end:'bottom top',scrub:true}});
  gsap.to('.hero-visual',{y:80,scale:.93,ease:'none',scrollTrigger:{trigger:'.hero',start:'top top',end:'bottom top',scrub:true}});

  // PINNED STORY: all elements physically move into place.
  const stage = document.querySelector('.flow-stage');
  if (stage) {
    const story = gsap.timeline({
      scrollTrigger:{trigger:'.flow-story',start:'top top',end:'bottom bottom',scrub:1.1,invalidateOnRefresh:true}
    });

    // Initial scattered states
    gsap.set('.node-request',{x:-220,y:-130,rotate:-7,opacity:.15,scale:.82});
    gsap.set('.node-checkout',{x:240,y:-140,rotate:8,opacity:.15,scale:.82});
    gsap.set('.node-risk',{x:-240,y:150,rotate:6,opacity:.15,scale:.82});
    gsap.set('.node-bank',{x:230,y:170,rotate:-7,opacity:.15,scale:.82});
    gsap.set('.flow-center',{scale:.5,opacity:0,filter:'blur(12px)'});

    story.to('.flow-center',{scale:1,opacity:1,filter:'blur(0px)',duration:1.1,ease:'power4.out'})
      .to('.node-request',{x:0,y:0,rotate:0,opacity:1,scale:1,duration:1.25,ease:'power4.out'},.35)
      .to('.node-checkout',{x:0,y:0,rotate:0,opacity:1,scale:1,duration:1.25,ease:'power4.out'},.55)
      .to('.node-risk',{x:0,y:0,rotate:0,opacity:1,scale:1,duration:1.25,ease:'power4.out'},.8)
      .to('.node-bank',{x:0,y:0,rotate:0,opacity:1,scale:1,duration:1.25,ease:'power4.out'},1.02)
      .to('.flow-progress span',{scaleX:1,duration:2.8,ease:'none'},.25)
      .to('.flow-line',{borderColor:'rgba(79,110,247,.30)',boxShadow:'0 0 80px rgba(79,110,247,.08)',duration:.8},1.35)
      // Cards orbit toward the center, leaving only result visible.
      .to('.node-request',{x:170,y:135,scale:.78,opacity:.28,duration:1.1,ease:'power3.inOut'},1.75)
      .to('.node-checkout',{x:-170,y:125,scale:.78,opacity:.28,duration:1.1,ease:'power3.inOut'},1.82)
      .to('.node-risk',{x:180,y:-130,scale:.78,opacity:.28,duration:1.1,ease:'power3.inOut'},1.9)
      .to('.node-bank',{x:-180,y:-130,scale:.78,opacity:.28,duration:1.1,ease:'power3.inOut'},1.98)
      .to('.flow-center',{scale:.78,opacity:.25,duration:.8},2.05)
      .to('.node-result',{opacity:1,scale:1,duration:.8,ease:'power4.out'},2.28)
      .to('.node-result',{boxShadow:'0 25px 80px rgba(34,201,131,.18)',borderColor:'rgba(34,201,131,.42)',duration:.5},2.6);
  }

  // Standard section reveals
  document.querySelectorAll('.reveal-up,.reveal-left,.reveal-right,.reveal-scale').forEach((el)=>{
    const x = el.classList.contains('reveal-left') ? -70 : el.classList.contains('reveal-right') ? 70 : 0;
    const y = x ? 0 : el.classList.contains('reveal-scale') ? 20 : 65;
    gsap.fromTo(el,{x,y,opacity:0,scale:el.classList.contains('reveal-scale') ? .96 : 1,filter:'blur(7px)'},{x:0,y:0,opacity:1,scale:1,filter:'blur(0px)',duration:.9,ease:'power4.out',scrollTrigger:{trigger:el,start:'top 84%',once:true}});
  });

  document.querySelectorAll('.reveal-stagger').forEach(group=>{
    gsap.from(group.children,{y:80,opacity:0,scale:.97,filter:'blur(6px)',duration:.85,stagger:.11,ease:'power4.out',scrollTrigger:{trigger:group,start:'top 82%',once:true}});
  });

  // Security cards feel like they fall into the row.
  gsap.from('.security-grid .feature-panel',{y:(i)=>-(50+i*12),opacity:0,scale:.97,filter:'blur(6px)',duration:.85,stagger:.1,ease:'power4.out',clearProps:'transform,filter,opacity',scrollTrigger:{trigger:'.security-grid',start:'top 88%',once:true}});

  // Portal visuals react slightly while scrolling.
  gsap.utils.toArray('.portal-card').forEach((card,i)=>{
    gsap.to(card.querySelector('.portal-visual'),{y:-18,ease:'none',scrollTrigger:{trigger:card,start:'top bottom',end:'bottom top',scrub:true}});
  });

  ScrollTrigger.refresh();

  // Refresh measurements after fonts, icons and responsive layout have fully settled.
  window.addEventListener('load',()=>ScrollTrigger.refresh(),{once:true});
  let refreshTimer;
  window.addEventListener('resize',()=>{
    clearTimeout(refreshTimer);
    refreshTimer=setTimeout(()=>ScrollTrigger.refresh(),180);
  },{passive:true});
}

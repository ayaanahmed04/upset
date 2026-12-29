'use strict';

function eventHeader(title,description,back){
  return h('header',{class:'event-header'},
    back?h('a',{class:'event-back',href:back.href,text:back.text}):null,
    h('h1',{class:'distressed',text:title}),
    description?h('p',{text:description}):null);
}

function eventTitle(event){
  return event.headline?event.name+' · '+event.headline:event.name;
}

function eventArchiveCard(event){
  const coverage=event.reviewed_bouts+(event.status==='results_only'?' official results':' reviewed bouts')+
    (event.pending_bouts?' · '+event.pending_bouts+' awaiting review':'');
  const fightNight=event.name==='UFC Fight Night'&&event.headline;
  return h('a',{class:'event-archive-link',href:eventUrl(event.slug)},
    h('time',{dateTime:event.date,text:niceDate(event.date)}),
    h('span',{class:'event-archive-title'},h('strong',{text:fightNight?event.headline:eventTitle(event)}),
      h('small',{text:(fightNight?event.name+' · ':'')+coverage})),
    h('span',{class:'event-row-arrow','aria-hidden':'true',text:'↗'}));
}

function renderEvents(data){
  const scheduled=data.scheduled;
  const recent=data.archived.slice(0,8),older=data.archived.slice(8);
  $('content').replaceChildren(...[
    eventHeader('Events'),
    scheduled?h('section',{class:'card event-upcoming'},
      h('div',null,h('span',{class:'eyebrow',text:'Upcoming · '+niceDate(scheduled.date)}),
        h('h2',{text:eventTitle(scheduled)}),h('p',{text:scheduled.venue})),
      h('a',{class:'btn primary',href:eventUrl(scheduled.slug),text:'View full card →'})):null,
    state.meta?.share_routes?h('div',{class:'event-extra-links event-tools'},
      h('a',{class:'event-time-link',href:'/time-machine',text:'Time Machine →'}),
      state.meta.upset_tracker?h('a',{class:'event-time-link',href:'/upsets',text:'Upset Tracker →'}):null):null,
    h('section',{class:'event-archive'},
      h('h2',{text:'Recent results'}),
      recent.length?h('div',{class:'event-list'},recent.map(eventArchiveCard)):
        h('p',{class:'muted',text:'Recent cards are unavailable in this release.'}),
      older.length?h('details',{class:'archive-more'},h('summary',{text:'Show '+older.length+' older cards'}),
        h('div',{class:'event-list'},older.map(eventArchiveCard))):null),
    data.historical?.length?h('section',{class:'event-archive'},
      h('h2',{text:'Historical results'}),h('div',{class:'event-list'},data.historical.map(eventArchiveCard))):null
  ].filter(Boolean));
}

function eventCountdown(startsAt){
  const start=new Date(startsAt),stamp=new Intl.DateTimeFormat('en-US',{
    hour:'numeric',minute:'2-digit',timeZoneName:'short'
  }).format(start);
  const node=h('p',{class:'event-time'});
  function refresh(){
    const minutes=Math.max(0,Math.ceil((start-Date.now())/60000));
    const days=Math.floor(minutes/1440),hours=Math.floor(minutes%1440/60);
    const remaining=days?days+'d '+hours+'h':hours?hours+'h '+minutes%60+'m':minutes+'m';
    node.textContent=minutes?'Early prelims at '+stamp+' · Starts in '+remaining:'Scheduled start was '+stamp+' · Results pending';
    if(minutes)setTimeout(()=>{if(node.isConnected)refresh();},60000);
  }
  refresh();
  return node;
}

function comparisonUrl(fighters,date,fixedCutoff=false){
  if(!fighters.every(fighter=>fighter.id))return null;
  const cutoff=fixedCutoff||date<localToday()?'?before='+encodeURIComponent(date):'';
  return viewerUrl('/compare/'+fighters.map(fighter=>encodeURIComponent(fighter.id)).join('/')+cutoff);
}

async function drawTimeMachine(signal){
  let previous=state.lastTimeMachineFight||'';
  try{previous=previous||sessionStorage.getItem('upset.timeMachine.last')||'';}catch{}
  const fight=await api('/api/time-machine?exclude='+encodeURIComponent(previous),signal);
  if(fight&&!signal.aborted){
    state.lastTimeMachineFight=fight.id;
    try{sessionStorage.setItem('upset.timeMachine.last',fight.id);}catch{}
  }
  return fight;
}

function renderTimeMachine(fight,signal){
  const card=h('article',{class:'card time-preset time-draw','aria-live':'polite'});
  const status=h('p',{class:'muted',role:'status',hidden:true});
  const another=h('button',{class:'btn',type:'button',text:'Draw another fight',disabled:!fight,onclick:async()=>{
    another.disabled=true;
    status.hidden=true;
    try{
      const next=await drawTimeMachine(signal);
      if(signal.aborted)return;
      if(next)showFight(next);
      else{
        status.textContent='No other matchups are available in this release.';
        status.hidden=false;
        return;
      }
    }catch{
      if(signal.aborted)return;
      status.textContent='Could not draw a fight. Try again.';
      status.hidden=false;
    }
    another.disabled=false;
    another.focus({preventScroll:true});
  }});
  function showFight(bout){
    card.replaceChildren(...(bout?[
      h('span',{class:'eyebrow',text:bout.label+' · '+niceDate(bout.date)}),
      h('h2',null,h('span',{text:bout.fighters[0].name}),h('small',{text:'vs'}),h('span',{text:bout.fighters[1].name})),
      h('div',{class:'time-actions'},
        h('a',{class:'btn primary',href:comparisonUrl(bout.fighters,bout.date,true),text:'Pre-fight comparison'}),
        h('a',{class:'event-back',href:fightUrl(bout.id),text:'View result'}))
    ]:[h('p',{class:'muted',text:'No Time Machine matchups are available in this release.'})]));
  }
  showFight(fight);
  $('content').replaceChildren(
    eventHeader('Time Machine','Draw a UFC title fight or verified main event at random and see how the matchup looked going in.',
      {href:viewerUrl('/events'),text:'← All events'}),
    card,h('div',{class:'time-controls'},another,status));
}

function upsetResultRow(bout){
  const {winner,opponent}=bout;
  const side=(fighter,won)=>h('div',{class:'upset-side'+(won?' upset-winner':'')},
    h('strong',{class:'upset-grade','aria-label':'Pre-fight rating '+fighter.grade,text:fighter.grade}),
    h('div',null,boutName(fighter),won?h('small',{text:'Winner'}):null));
  return h('article',{class:'card upset-result'},
    h('div',{class:'upset-result-summary'},
      h('time',{dateTime:bout.date,text:niceDate(bout.date)}),
      h('span',{text:bout.gap+' rating points lower'})),
    h('div',{class:'upset-result-pair'},side(winner,true),h('span',{class:'upset-vs',text:'vs'}),side(opponent,false)),
    h('div',{class:'upset-result-foot'},
      h('span',{class:'muted',text:[bout.method?.replace('Decision - Unanimous','Unanimous decision').replace('Decision - Split','Split decision'),bout.title?'Title fight':null].filter(Boolean).join(' · ')}),
      h('div',{class:'event-extra-links'},
        h('a',{class:'event-back',href:comparisonUrl([winner,opponent],bout.date),text:'Pre-fight comparison'}),
        h('a',{class:'event-back',href:fightUrl(bout.id),text:'Fight details'}))));
}

function renderUpsets(data){
  const header=eventHeader('Upset Tracker','The fighter with the lower pre-fight UPSET rating won. See the result and the numbers each fighter brought in.',
    {href:viewerUrl('/events'),text:'← All events'});
  if(!data){
    $('content').replaceChildren(header,h('p',{class:'card',text:'The tracker is available with the verified experimental v4 rating.'}));
    return;
  }
  const results=h('div',{class:'upset-results',id:'upset-results'});
  const biggest=h('button',{type:'button',class:'btn',text:'Biggest rating gaps','aria-controls':'upset-results',onclick:()=>select(false)});
  const latest=h('button',{type:'button',class:'btn',text:'Most recent','aria-controls':'upset-results',onclick:()=>select(true)});
  const more=h('button',{type:'button',class:'btn upset-more',hidden:true});
  function select(recent){
    biggest.setAttribute('aria-pressed',String(!recent));
    latest.setAttribute('aria-pressed',String(recent));
    const bouts=recent?data.latest_upsets:data.biggest;
    results.replaceChildren(...(bouts.length?bouts.slice(0,6).map(upsetResultRow):[h('p',{class:'muted',text:'No eligible results in this release.'})]));
    more.hidden=bouts.length<=6;
    more.textContent='Show '+(bouts.length-6)+' more results';
    more.onclick=()=>{
      results.append(...bouts.slice(6).map(upsetResultRow));
      results.children[6].querySelector('a')?.focus();
      more.hidden=true;
    };
  }
  select(false);
  const upcoming=data.upcoming;
  $('content').replaceChildren(...[header,
    h('div',{class:'upset-guide'},
      h('p',null,h('strong',{text:'What’s the gap? '}),'If a fighter rated 69 beats someone rated 89, they won from 20 rating points lower. Ratings are experimental and use only fights before that bout.'),
      h('details',{class:'upset-method'},h('summary',{text:'Which fights count?'}),
        h('p',{text:'Both fighters need at least '+data.minimum_prior_bouts+' prior recorded UFC fights and a rating updated within the previous 730 days. The tracker counts decisive reviewed results where the winner had a lower rating.'}),
        h('p',{text:int(data.upset_count)+' such wins in '+int(data.eligible_bouts)+' eligible bouts, '+niceDate(data.first)+'–'+niceDate(data.latest)+'.'}))),
    h('div',{class:'upset-toggle',role:'group','aria-label':'Order results'},biggest,latest),results,more,
    h('details',{class:'card upset-repeat-section'},h('summary',null,h('strong',{text:'Fighters who did it more than once'})),
      h('p',{class:'muted',text:niceDate(data.recent_since)+'–'+niceDate(data.latest)}),
      data.repeat_winners.length?h('div',{class:'event-archive-grid'},data.repeat_winners.map(row=>
        h('article',{class:'upset-repeat'},boutName(row.fighter),
          h('p',{text:row.wins+' wins in '+row.opportunities+' eligible bouts as the lower-rated fighter'}),
          h('ul',null,row.recent_results.map(bout=>h('li',null,
            h('a',{class:'event-back',href:fightUrl(bout.id),text:bout.opponent.name}),
            ' · '+niceDate(bout.date)+' · '+bout.gap+' rating points lower')))))):
        h('p',{class:'muted',text:'No fighter has two qualifying wins in this period.'})),
    upcoming?.bouts.length?h('section',{class:'event-archive'},h('h2',{text:'Close ratings at '+upcoming.name}),
      h('p',{class:'muted',text:'Within '+data.close_gap+' rating points using fights before '+niceDate(upcoming.before)}),
      h('div',{class:'event-archive-grid'},upcoming.bouts.map(bout=>
        h('a',{class:'card time-preset time-link',href:comparisonUrl(bout.fighters,upcoming.before)},
          h('strong',{text:bout.fighters.map(fighter=>fighter.name).join(' vs ')}),
          h('small',{text:'Experimental ratings '+bout.fighters.map(fighter=>fighter.grade).join(' / ')})))),
      h('a',{class:'event-time-link',href:eventUrl(upcoming.slug),text:'View full card →'})):null
  ].filter(Boolean));
}

function boutName(fighter){
  return fighter.id?h('a',{class:'event-fighter',href:viewerUrl('/fighter/'+encodeURIComponent(fighter.id)),text:fighter.name})
    :h('span',{text:fighter.name});
}

function boutResult(bout){
  if(bout.status==='pending'&&!bout.identity_pending)return bout.discrepancy?'Result time under review':'Bout coverage pending';
  if(bout.status==='scheduled')return bout.rounds+' rounds';
  const method=bout.outcome==='draw'?'Draw':bout.outcome==='nc'?'No contest':bout.method||'Method unavailable';
  return [method,bout.round?'R'+bout.round:null,bout.time,bout.identity_pending?'Fighter identities awaiting review':null].filter(Boolean).join(' · ');
}

function eventBoutRow(bout,event){
  const compare=bout.status==='results_only'?null:comparisonUrl(bout.fighters,event.date);
  return h('article',{class:'card event-bout'},
    h('div',{class:'event-pair'},bout.fighters.map(fighter=>{
      const winner=bout.identity_pending?bout.winner_name===fighter.name:bout.winner_id&&bout.winner_id===fighter.id;
      return h('div',{class:winner?'event-winner':null},boutName(fighter),winner?h('span',{class:'event-win',text:'WIN'}):null);
    })),
    h('div',{class:'event-bout-summary'},
      h('span',{text:bout.division||'Division unavailable'}),
      bout.title&&!bout.division?.includes('Title')?h('span',{class:'title-tag',text:'TITLE'}):null,
      h('strong',{text:boutResult(bout)}),
      bout.discrepancy?h('p',null,bout.discrepancy.reason,' ',h('a',{class:'event-back',href:bout.discrepancy.source_url,
        target:'_blank',rel:'noopener',text:'Official scorecard ↗'})):null,
      bout.grade_gap!=null?h('a',{class:'event-back grade-context',href:'/upsets',
        text:bout.grade_gap+'-point grade gap'}):null),
    h('div',{class:'event-bout-actions'},
      ['reviewed','results_only'].includes(bout.status)&&!event.detail?h('a',{class:'btn',href:fightUrl(bout.id),
        text:bout.status==='results_only'?'Official result':'Fight stats'}):null,
      compare?h('a',{class:'btn',href:compare,text:bout.status==='scheduled'?'Compare':'Pre-fight comparison'}):null));
}

function renderEvent(event){
  const scheduled=event.status==='scheduled';
  const groups=new Map();
  for(const bout of event.bouts){
    const group=bout.group||(bout.status==='reviewed'?'Reviewed results':'Awaiting review');
    if(!groups.has(group))groups.set(group,[]);
    groups.get(group).push(bout);
  }
  $('content').replaceChildren(
    eventHeader(eventTitle(event),[niceDate(event.date),event.venue].filter(Boolean).join(' · '),
      {href:viewerUrl('/events'),text:'← All events'}),
    h('div',{class:'event-context'},
      scheduled?eventCountdown(event.starts_at):h('p',{text:event.reviewed_bouts+(event.status==='results_only'?' official results · paired stats unavailable':' reviewed bouts')+
        (event.pending_bouts?' · '+event.pending_bouts+' awaiting review':'')}),
      event.source_url?h('a',{href:event.source_url,target:'_blank',rel:'noopener',text:'Official UFC card ↗'}):null),
    ...[...groups].map(([group,bouts])=>h('section',{class:'event-group'},
      h('h2',{text:group}),h('div',{class:'event-bout-list'},bouts.map(bout=>eventBoutRow(bout,event))))));
}

function fightClock(seconds){
  return seconds==null?'—':Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
}

function attemptText(made,attempted){
  return made==null||attempted==null?'—':made+' / '+attempted;
}

function fightStatsTable(label,fighters,stats){
  const fields=[
    ['Significant strikes',side=>attemptText(side.sig_strikes_landed,side.sig_strikes_attempted)],
    ['Takedowns',side=>attemptText(side.takedowns_landed,side.takedowns_attempted)],
    ['Knockdowns',side=>side.knockdowns??'—'],
    ['Submission attempts',side=>side.submission_attempts??'—'],
    ['Control time',side=>fightClock(side.control_seconds)]
  ];
  return h('div',{class:'event-stats-scroll'},
    h('table',{class:'event-stats'},
      h('caption',{class:'co-sr-only',text:label}),
      h('thead',null,h('tr',null,h('th',{scope:'col',text:'Statistic'}),
        fighters.map(fighter=>h('th',{scope:'col',text:fighter.name})))),
      h('tbody',null,fields.map(([name,value])=>h('tr',null,h('th',{scope:'row',text:name}),
        stats.map(side=>h('td',{text:value(side)})))))));
}

function renderFight(fight){
  const back=fight.event?{href:eventUrl(fight.event.slug),text:'← '+eventTitle(fight.event)}:
    {href:viewerUrl('/events'),text:'← All events'};
  $('content').replaceChildren(...[
    eventHeader(fight.fighters.map(fighter=>fighter.name).join(' vs '),
      [niceDate(fight.date),fight.division].filter(Boolean).join(' · '),back),
    eventBoutRow(fight,{date:fight.date,detail:true}),
    !fight.totals?h('p',{class:'card event-totals',text:'Official result. Paired fight statistics are unavailable for this bout.'}):
    h('section',{class:'card event-totals'},
      h('h2',{text:'Fight totals'}),
      h('p',{class:'muted',text:'Recorded fight time '+fightClock(fight.totals[0].fight_duration_seconds)+' · Made / attempted where shown.'}),
      fightStatsTable('Fight totals',fight.fighters,fight.totals)),
    fight.totals?h('section',{class:'event-rounds'},h('h2',{text:'Round by round'}),
      fight.rounds.length?fight.rounds.map(round=>h('details',{class:'card event-round'},
        h('summary',{text:'Round '+round.round}),fightStatsTable('Round '+round.round,fight.fighters,round.stats))):
        h('p',{class:'muted',text:'Paired round statistics are unavailable for this fight.'})):null,
    h('div',{class:'event-context'},
      fight.amended?h('p',{text:'Result uses the reviewed amendment.'}):null,
      fight.source_url?h('a',{href:fight.source_url,target:'_blank',rel:'noopener',text:'View source ↗'}):null)].filter(Boolean));
}

// Early sportsbook moneylines for the Upset Tracker, before fight-week prices are published. Display only: no forecast, lock or
// grade reads these. Every book seen is in data/published/early_lines/.
const EARLY_LINES = {
  'ufc-fight-night-january-16-2027': {observed_on: '2026-12-28', bouts: [
    {fighters: ['Yair Rodriguez', 'Steve Garcia'], american: [114, -135], book: 'DraftKings', source: 'https://www.sportsline.com/ufc/event/31001890/odds/'},
    {fighters: ['Daniel Rodriguez', 'Roberto Soldić'], american: [425, -650], book: 'theScore Bet', source: 'https://www.covers.com/sport/mma/ufc/odds'},
  ]},
};

// Published UFC sheets. Scores are net of deductions and use red, blue corner order.
const OFFICIAL_SCORECARDS = {
"ufc:ufc-335:1": {
  "date": "2026-12-12",
  "red": "f795f689-3c5a-47e9-bcbf-654f5200baf2",
  "blue": "9a5875ac-dec5-4a7b-bbf5-2b0b525c412a",
  "names": [
   "Roque Conceicao",
   "Nilson Rojas"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-conceicao-vs-rojas.jpg?itok=BI0dweP_",
  "judges": [
   {
    "name": "Junichiro Kamijo",
    "rounds": [
     [
      9,
      10
     ],
     [
      10,
      8
     ],
     [
      10,
      9
     ]
    ],
    "total": [
     29,
     27
    ]
   },
   {
    "name": "Chris Lee",
    "rounds": [
     [
      9,
      10
     ],
     [
      10,
      8
     ],
     [
      10,
      9
     ]
    ],
    "total": [
     29,
     27
    ]
   },
   {
    "name": "Tony Weeks",
    "rounds": [
     [
      10,
      9
     ],
     [
      10,
      9
     ],
     [
      10,
      9
     ]
    ],
    "total": [
     30,
     27
    ]
   }
  ]
 },
 "ufc:ufc-335:2": {
  "date": "2026-12-12",
  "red": "8f45d7be-1802-49bf-a0ab-4ef8c4c07cae",
  "blue": "eede92aa-7175-4ee7-a109-2f7fa12968c2",
  "names": [
   "Angela Hill",
   "Shanelle Dyer"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-hill-vs-dyer.jpg?itok=6_xpudIU",
  "judges": [
   {
    "name": "Mike Bell",
    "rounds": [
     [
      10,
      9
     ],
     [
      10,
      9
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     29,
     28
    ]
   },
   {
    "name": "Derek Cleary",
    "rounds": [
     [
      10,
      9
     ],
     [
      10,
      9
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     29,
     28
    ]
   },
   {
    "name": "Sal D'Amato",
    "rounds": [
     [
      10,
      9
     ],
     [
      10,
      9
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     29,
     28
    ]
   }
  ]
 },
 "ufc:ufc-335:3": {
  "date": "2026-12-12",
  "red": "db78cf59-113d-4a96-8b17-c42f6c9a0a63",
  "blue": "8320d98a-3593-4f79-b03c-517632166807",
  "names": [
   "Malcolm Wellmaker",
   "John Yannis"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-wellmaker-vs-yannis.jpg?itok=-ANW0_-u",
  "judges": [
   {
    "name": "Ben Cartlidge",
    "rounds": [
     [
      10,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     28,
     29
    ]
   },
   {
    "name": "Mark Smith",
    "rounds": [
     [
      10,
      9
     ],
     [
      10,
      9
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     29,
     28
    ]
   },
   {
    "name": "Clemens Werner",
    "rounds": [
     [
      10,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     28,
     29
    ]
   }
  ]
 },
 "ufc:ufc-335:4": {
  "date": "2026-12-12",
  "red": "22b79de7-84b8-439b-9c5c-2d0653537a30",
  "blue": "2a6e63b1-d09b-44c7-9782-972c8e1b44c9",
  "names": [
   "Jacqueline Cavalcanti",
   "Michelle Montague"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-cavalcanti-vs-montague.jpg?itok=bX-Bun6f",
  "judges": [
   {
    "name": "Derek Cleary",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   },
   {
    "name": "Sal D'Amato",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   },
   {
    "name": "Ron McCarthy",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   }
  ]
 },
 "ufc:ufc-335:5": {
  "date": "2026-12-12",
  "red": "c96cc37e-f1b3-4081-af88-0c53987c73ec",
  "blue": "a1637466-d212-4742-bea7-d0df2a455cd4",
  "names": [
   "Quentin Pasley",
   "Junior Tafa"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-pasley-vs-tafa.jpg?itok=uICVGF9o",
  "judges": [
   {
    "name": "Junichiro Kamijo",
    "rounds": [],
    "total": null
   },
   {
    "name": "Chris Lee",
    "rounds": [],
    "total": null
   },
   {
    "name": "Tony Weeks",
    "rounds": [],
    "total": null
   }
  ]
 },
 "ufc:ufc-335:6": {
  "date": "2026-12-12",
  "red": "45be406a-baa2-4151-adf7-558b6fad9f29",
  "blue": "c4086ed4-788f-4d19-9544-352f5fe59be2",
  "names": [
   "Chris Gutierrez",
   "Cody Haddon"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-gutierrez-vs-haddon.jpg?itok=e_JS6_3a",
  "judges": [
   {
    "name": "Derek Cleary",
    "rounds": [
     [
      9,
      10
     ]
    ],
    "total": [
     9,
     10
    ]
   },
   {
    "name": "Eric Colon",
    "rounds": [
     [
      9,
      10
     ]
    ],
    "total": [
     9,
     10
    ]
   },
   {
    "name": "Ron McCarthy",
    "rounds": [
     [
      9,
      10
     ]
    ],
    "total": [
     9,
     10
    ]
   }
  ]
 },
 "ufc:ufc-335:7": {
  "date": "2026-12-12",
  "red": "31877e6e-9e54-477a-a391-ef1cf8c0bcd4",
  "blue": "98f9ba12-11cb-4fdb-a9af-cf5d7e3a9cba",
  "names": [
   "Chase Hooper",
   "Chris Padilla"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-hooper-vs-padilla.jpg?itok=EwdjOxxp",
  "judges": [
   {
    "name": "Ben Cartlidge",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   },
   {
    "name": "Tony Weeks",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   },
   {
    "name": "Clemens Werner",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   }
  ]
 },
 "ufc:ufc-335:8": {
  "date": "2026-12-12",
  "red": "816e703a-0290-4446-98ea-8ae3e1cad540",
  "blue": "2aa833da-ae96-43ab-813e-a3d1be66e353",
  "names": [
   "Kyler Phillips",
   "Ethyn Ewing"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-phillips-vs-ewing.jpg?itok=unUZ1vTd",
  "judges": [
   {
    "name": "Mike Bell",
    "rounds": [
     [
      10,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     28,
     29
    ]
   },
   {
    "name": "Sal D'Amato",
    "rounds": [
     [
      9,
      10
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     27,
     30
    ]
   },
   {
    "name": "Ron McCarthy",
    "rounds": [
     [
      10,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     28,
     29
    ]
   }
  ]
 },
 "ufc:ufc-335:9": {
  "date": "2026-12-12",
  "red": "9b27b9c7-1b5f-43df-aac0-99e4ab997cbf",
  "blue": "a8204d52-cf33-4827-a698-676b1b086325",
  "names": [
   "Damian Pinas",
   "Chris Ewert"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-pinas-vs-ewert.jpg?itok=2oJpozPF",
  "judges": [
   {
    "name": "Ben Cartlidge",
    "rounds": [],
    "total": null
   },
   {
    "name": "Junichiro Kamijo",
    "rounds": [],
    "total": null
   },
   {
    "name": "Chris Lee",
    "rounds": [],
    "total": null
   }
  ]
 },
 "ufc:ufc-335:10": {
  "date": "2026-12-12",
  "red": "2f1e8b72-5466-4eee-acf2-34d5f32a460a",
  "blue": "c3e2e8f2-7a6b-4034-9579-e8fc2234bed9",
  "names": [
   "King Green",
   "Jared Gordon"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-green-vs-gordon.jpg?itok=NXDO6RuL",
  "judges": [
   {
    "name": "Mike Bell",
    "rounds": [
     [
      9,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     27,
     29
    ]
   },
   {
    "name": "Eric Colon",
    "rounds": [
     [
      9,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     27,
     29
    ]
   },
   {
    "name": "Clemens Werner",
    "rounds": [
     [
      9,
      9
     ],
     [
      9,
      10
     ],
     [
      9,
      10
     ]
    ],
    "total": [
     27,
     29
    ]
   }
  ],
  "note": "King Green lost one point for an eye poke in Round 1. Round scores include the deduction."
 },
 "ufc:ufc-335:11": {
  "date": "2026-12-12",
  "red": "30b06395-5469-42b4-884a-aad790f0ea27",
  "blue": "4b6f0dbc-4752-47e7-874e-7fd7cc039289",
  "names": [
   "Brandon Moreno",
   "Charles Johnson"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-moreno-vs-johnson.jpg?itok=yIyNoDsQ",
  "judges": [
   {
    "name": "Ben Cartlidge",
    "rounds": [
     [
      9,
      10
     ],
     [
      10,
      9
     ],
     [
      10,
      9
     ]
    ],
    "total": [
     29,
     28
    ]
   },
   {
    "name": "Derek Cleary",
    "rounds": [
     [
      9,
      10
     ],
     [
      10,
      9
     ],
     [
      10,
      9
     ]
    ],
    "total": [
     29,
     28
    ]
   },
   {
    "name": "Sal D'Amato",
    "rounds": [
     [
      9,
      10
     ],
     [
      10,
      9
     ],
     [
      10,
      9
     ]
    ],
    "total": [
     29,
     28
    ]
   }
  ]
 },
 "ufc:ufc-335:12": {
  "date": "2026-12-12",
  "red": "bb826765-47c1-4238-9c17-f77e59518192",
  "blue": "4acdfb7f-6cb9-4a8b-b4ff-496ca5dec879",
  "names": [
   "Alex Pereira",
   "Sergei Pavlovich"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/1211226-official-scorecard-pereira-vs-pavlovich.jpg?itok=eqobdLyI",
  "judges": [
   {
    "name": "Mike Bell",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   },
   {
    "name": "Chris Lee",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   },
   {
    "name": "Ron McCarthy",
    "rounds": [
     [
      10,
      9
     ]
    ],
    "total": [
     10,
     9
    ]
   }
  ]
 },
 "ufc:ufc-335:13": {
  "date": "2026-12-12",
  "red": "b23f038d-6c50-48db-8112-0485813ca615",
  "blue": "e0e10e1e-9482-4b06-a7c2-2c6bdb13e05a",
  "names": [
   "Charles Oliveira",
   "Diego Lopes"
  ],
  "source": "https://ufc.com/images/styles/inline/s3/2026-12/121226-official-scorecard-oliveria-vs-lopes.jpg?itok=jDTWUPDr",
  "judges": [
   {
    "name": "Derek Cleary",
    "rounds": [],
    "total": null
   },
   {
    "name": "Eric Colon",
    "rounds": [],
    "total": null
   },
   {
    "name": "Sal D'Amato",
    "rounds": [],
    "total": null
   }
  ]
 },
  "cito:cryptocom-ufc-331-jsonapi-13": {
    "date": "2026-09-19",
    "red": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "blue": "cf8c533a-f955-48b5-9b98-8e4d5960b16f",
    "names": ["Joshua Van", "Alexandre Pantoja"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-09/091926-official-scorecard-van-vs-pantoja_0.jpg?itok=4bYwGSGI",
    "judges": [{"name": "Sal D'Amato", "rounds": [[10, 9], [10, 9], [10, 9], [9, 10], [10, 9]], "total": [49, 46]}, {"name": "Derek Cleary", "rounds": [[9, 10], [10, 9], [10, 9], [9, 10], [10, 9]], "total": [48, 47]}, {"name": "Ron McCarthy", "rounds": [[10, 9], [10, 9], [10, 9], [10, 9], [10, 9]], "total": [50, 45]}]
  },
  "cito:c85b530861145935": {
    "date": "2026-05-09",
    "red": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "blue": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "names": ["Joshua Van", "Tatsuro Taira"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-05/Van-UFC-328-Chimaev-vs.-Strickland---Scorecards---Van-vs.-Taira.jpg?itok=3upugY5-",
    "judges": [{"name": "Ricardo Almeida", "rounds": [[9, 10], [10, 9], [10, 9], [9, 10]], "total": [38, 38]}, {"name": "Eric Colon", "rounds": [[9, 10], [10, 9], [10, 8], [10, 9]], "total": [39, 36]}, {"name": "Sal D'Amato", "rounds": [[9, 10], [10, 9], [10, 8], [9, 10]], "total": [38, 37]}]
  },
  "kaggle_ufc_1994_2026:f722b96ae6862843": {
    "date": "2025-06-28",
    "red": "bf5effa9-3d9e-4ce4-a6c4-4519562b5678",
    "blue": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "names": ["Brandon Royval", "Joshua Van"],
    "source": "https://ufc.com/images/styles/inline/s3/2025-06/062825-ufc-317-official-scorecard-royval-vs-van.png?itok=8axIE_6J",
    "judges": [{"name": "Mike Bell", "rounds": [[9, 10], [10, 9], [9, 10]], "total": [28, 29]}, {"name": "Ron McCarthy", "rounds": [[9, 10], [10, 9], [9, 10]], "total": [28, 29]}, {"name": "Clemens Werner", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}]
  },
  "kaggle_ufc_1994_2026:af3e43049bc86fe9": {
    "date": "2025-03-08",
    "red": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "blue": "ad364a4e-b912-4bb7-b96e-62be33711868",
    "names": ["Joshua Van", "Rei Tsuruya"],
    "source": "https://ufc.com/images/styles/inline/s3/2025-03/Screenshot%202025-03-08%20at%207.01.43%E2%80%AFPM.png?itok=yBl6NGW9",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Ben Cartlidge", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Derek Cleary", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}]
  },
  "kaggle_ufc_1994_2026:b6a87389bdc36a00": {
    "date": "2025-06-07",
    "red": "4e43ad6a-3c4a-429d-8f60-999cbc093973",
    "blue": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "names": ["Bruno Silva", "Joshua Van"],
    "source": "https://ufc.com/images/styles/inline/s3/2025-06/Screenshot%202025-06-07%20at%206.58.14%E2%80%AFPM.png?itok=W42Qk0rO",
    "judges": [{"name": "Adrian Castro", "rounds": [[9, 10], [9, 10]], "total": [18, 20]}, {"name": "Eric Colon", "rounds": [[9, 10], [9, 10]], "total": [18, 20]}, {"name": "Sal D'Amato", "rounds": [[9, 10], [8, 10]], "total": [17, 20]}]
  },
  "kaggle_ufc_1994_2026:d38029cf47e54cf7": {
    "date": "2024-12-07",
    "red": "caa2f19c-5cf3-45c5-8d6a-61bbb24a320e",
    "blue": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "names": ["Cody Durden", "Joshua Van"],
    "source": "https://ufc.com/images/styles/inline/s3/2024-12/12072024-UFC-310-SCORECARD-DURDEN-VS-VAN.PNG?itok=DQVZV0EF",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Eric Colon", "rounds": [[9, 10], [9, 10], [8, 10]], "total": [26, 30]}, {"name": "Ron McCarthy", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}]
  },
  "kaggle_ufc_1994_2026:dae8ad2e03aa4a9a": {
    "date": "2024-09-14",
    "red": "452d5dde-e40c-442a-9f45-addb158900f8",
    "blue": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "names": ["Edgar Chairez", "Joshua Van"],
    "source": "https://ufc.com/images/styles/inline/s3/2024-09/091424-Chairez-vs-Van-Official-Scorecard-UFC-306.png?itok=T1-gApG8",
    "judges": [{"name": "Adalaide Byrd", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Ben Cartlidge", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Chris Lee", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}]
  },
  "kaggle_ufc_1994_2026:8a0fc4624578a7e4": {
    "date": "2023-11-11",
    "red": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "blue": "c7047b83-1474-41cf-9dab-3dc1b511ae44",
    "names": ["Joshua Van", "Kevin Borjas"],
    "source": "https://ufc.com/images/styles/inline/s3/2023-11/Screen%20Shot%202023-11-11%20at%204.01.20%20PM.png?itok=sh3xoYp2",
    "judges": [{"name": "Dave Tirelli", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}, {"name": "Bryan Miner", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}, {"name": "Chris Bolinski", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}]
  },
  "kaggle_ufc_1994_2026:d3a9aceeb7e23580": {
    "date": "2023-07-08",
    "red": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "blue": "452d5dde-e40c-442a-9f45-addb158900f8",
    "names": ["Tatsuro Taira", "Edgar Chairez"],
    "source": "https://ufc.com/images/styles/inline/s3/2023-07/Screen%20Shot%202023-07-08%20at%206.36.53%20PM.png?itok=kwgH6Qai",
    "judges": [{"name": "Adalaide Byrd", "rounds": [[10, 9], [10, 8], [9, 10]], "total": [29, 27]}, {"name": "Ben Cartlidge", "rounds": [[10, 9], [10, 8], [9, 10]], "total": [29, 27]}, {"name": "Derek Cleary", "rounds": [[10, 9], [10, 8], [9, 10]], "total": [29, 27]}]
  },
  "kaggle_ufc_1994_2026:fbbb9e72900b71f5": {
    "date": "2025-12-06",
    "red": "30b06395-5469-42b4-884a-aad790f0ea27",
    "blue": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "names": ["Brandon Moreno", "Tatsuro Taira"],
    "source": "https://ufc.com/images/styles/inline/s3/2025-12/UFC%20323%20Dvalishvili%20vs.%20Yan%202%20-%20Scorecards%20-%20Moreno%20vs.%20Taira%5B1%5D.jpg?itok=EFwfdRqD",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Ben Cartlidge", "rounds": [[9, 10]], "total": [9, 10]}, {"name": "Derek Cleary", "rounds": [[9, 10]], "total": [9, 10]}]
  },
  "kaggle_ufc_1994_2026:fd29123ff92789e4": {
    "date": "2024-01-13",
    "red": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "blue": "cd3873e2-f550-42d7-b896-26eef1d864eb",
    "names": ["Joshua Van", "Felipe Bunes"],
    "source": "https://ufc.com/images/styles/inline/s3/2024-01/011324-ufc-vegas-84-scorecard_van-def-bunes.jpg?itok=xpJHRqfL",
    "judges": [{"name": "Derek Cleary", "rounds": [[9, 10]], "total": [9, 10]}, {"name": "Chris Lee", "rounds": [[9, 10]], "total": [9, 10]}, {"name": "Ron McCarthy", "rounds": [[9, 10]], "total": [9, 10]}]
  },
  "kaggle_ufc_1994_2026:c2cdeb207cce5ceb": {
    "date": "2023-06-24",
    "red": "a1a464c3-8a72-49fc-b813-27f296435290",
    "blue": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "names": ["Zhalgas Zhumagulov", "Joshua Van"],
    "source": "https://ufc.com/images/styles/inline/s3/2023-06/Notification_Center.jpg?itok=nDHF1ja8",
    "judges": [{"name": "Eric Colon", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Sal D'Amato", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Barry Luxenberg", "rounds": [[10, 9], [9, 10], [10, 9]], "total": [29, 28]}]
  },
  "kaggle_ufc_1994_2026:80108a70c4afa6c2": {
    "date": "2024-07-13",
    "red": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "blue": "4b6f0dbc-4752-47e7-874e-7fd7cc039289",
    "names": ["Joshua Van", "Charles Johnson"],
    "source": "https://ufc.com/images/styles/inline/s3/2024-07/071324-Van-vs-Johnson-scorecard.png?itok=qXwI78A3",
    "judges": [{"name": "Mark Sanchez", "rounds": [[9, 10], [9, 10]], "total": [18, 20]}, {"name": "Chris Lee", "rounds": [[10, 9], [9, 10]], "total": [19, 19]}, {"name": "Dean Abeyta", "rounds": [[10, 9], [10, 9]], "total": [20, 18]}]
  },
  "kaggle_ufc_1994_2026:7f14be4e45bca6bd": {
    "date": "2024-06-15",
    "red": "7926e415-10ac-4ac4-b846-84514a2d92e0",
    "blue": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "names": ["Alex Perez", "Tatsuro Taira"],
    "source": "https://ufc.com/images/styles/inline/s3/2024-06/Perez_vs__Taira_pdf.jpg?itok=nfVhLiTj",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Sal D'Amato", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Chris Lee", "rounds": [[10, 9]], "total": [10, 9]}]
  },
  "kaggle_ufc_1994_2026:84f6de7c99779e5f": {
    "date": "2023-12-09",
    "red": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "blue": "ec47e5e2-3e63-4f12-8e22-ac54ca6448c0",
    "names": ["Tatsuro Taira", "Carlos Hernandez"],
    "source": "https://ufc.com/images/styles/inline/s3/2023-12/UFC%20Fight%20Night%20Song%20vs.%20Gutierrez%20-%20Scorecards%20-%20Taira%20vs.%20Hernandez.jpg?itok=7960zLjN",
    "judges": [{"name": "Sal D'Amato", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Chris Leben", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Ron McCarthy", "rounds": [[10, 8]], "total": [10, 8]}]
  },
  "kaggle_ufc_1994_2026:22f1133d02700bb2": {
    "date": "2022-05-14",
    "red": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "blue": "5cf066ad-2d81-43e1-a4c3-0a7df9205cd3",
    "names": ["Tatsuro Taira", "Carlos Candelario"],
    "source": "https://ufc.com/images/styles/inline/s3/2022-05/02-UFC-Fight-Night-Blachowicz-Rakic-Scorecards_Taira-Candelario.jpg?itok=4YjYm3cM",
    "judges": [{"name": "Derek Cleary", "rounds": [[10, 9], [10, 9], [10, 8]], "total": [30, 26]}, {"name": "Ron McCarthy", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Adalaide Byrd", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}]
  },
  "kaggle_ufc_1994_2026:fac560495e61d34c": {
    "date": "2022-10-15",
    "red": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "blue": "63fdab34-7772-4ab1-a585-9d64ef8358a9",
    "names": ["Tatsuro Taira", "CJ Vergara"],
    "source": "https://ufc.com/images/styles/inline/s3/2022-10/101522-Scorecard-Vergara-Taira.jpg?itok=Wjz_ywif",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Tony Weeks", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Junichiro Kamijo", "rounds": [[10, 9]], "total": [10, 9]}]
  },
  "kaggle_ufc_1994_2026:dfa692db6d39330c": {
    "date": "2025-12-06",
    "red": "cf8c533a-f955-48b5-9b98-8e4d5960b16f",
    "blue": "45505fe3-2b68-42cc-8a29-8c71b5280f07",
    "names": ["Alexandre Pantoja", "Joshua Van"],
    "source": "https://ufc.com/images/styles/inline/s3/2025-12/Van-scorecard-323.png?itok=M7A6Plnr",
    "judges": [{"name": "Sal D'Amato", "rounds": [], "total": null}, {"name": "Chris Lee", "rounds": [], "total": null}, {"name": "Ron McCarthy", "rounds": [], "total": null}]
  },
  "ufc:ufc-334:8": {
    "date": "2026-11-14",
    "red": "0815a560-a417-4d83-b4f4-6dc20927bbbf",
    "blue": "c4241e92-47de-4c99-af15-7b860426e389",
    "names": ["Stephen Thompson", "Charles Radtke"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-thompson-vs-radtke.jpg?itok=UFFx5Hzg",
    "judges": [{"name": "Mike Bell", "rounds": [[9, 10], [10, 9]], "total": [19, 19]}, {"name": "Sal D'Amato", "rounds": [[9, 10], [10, 9]], "total": [19, 19]}, {"name": "Marcel Varela", "rounds": [[9, 10], [10, 9]], "total": [19, 19]}]
  },
  "ufc:ufc-334:1": {
    "date": "2026-11-14",
    "red": "f1c78dc6-e3ee-4533-99ff-049afadf4a92",
    "blue": "b976a85f-7a47-4184-82cf-979f98c560ea",
    "names": ["Evan Elder", "Samuel Sanches"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-elder-vs-sanches.jpg?itok=DvqH8KDa",
    "judges": [{"name": "David Bruce", "rounds": [[10, 9], [10, 9], [10, 8]], "total": [30, 26]}, {"name": "Adrian Castro", "rounds": [[10, 9], [10, 9], [10, 8]], "total": [30, 26]}, {"name": "Chris Lee", "rounds": [[10, 9], [10, 9], [10, 8]], "total": [30, 26]}]
  },
  "ufc:ufc-334:2": {
    "date": "2026-11-14",
    "red": "4374d864-e9a3-4c19-a6d2-c066c98d57ca",
    "blue": "906aa9b8-e132-494b-a6b6-6cdd7966dc80",
    "names": ["Alatengheili", "Juan Diaz"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-ufc-334-official-scorecard-alatengheli-vs-diaz.jpg?itok=cl-CjuWK",
    "judges": [{"name": "Mike Bell", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}, {"name": "Eric Colon", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}, {"name": "Marcel Varela", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}]
  },
  "ufc:ufc-334:3": {
    "date": "2026-11-14",
    "red": "3564b7bc-68ef-409f-9d40-a9a9250f3212",
    "blue": "f37d6b2f-aa3c-4a40-b143-1d92d4d03db3",
    "names": ["Macy Chiasson", "Bia Mesquita"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecards-chiasson-vs-mesquita.jpg?itok=cCgRXHw5",
    "judges": [{"name": "Chris Bolinski", "rounds": [], "total": null}, {"name": "Sal D'Amato", "rounds": [], "total": null}, {"name": "Darryl Porter", "rounds": [], "total": null}]
  },
  "ufc:ufc-334:4": {
    "date": "2026-11-14",
    "red": "c3e2e8f2-7a6b-4034-9579-e8fc2234bed9",
    "blue": "61293cb0-f6d5-423d-ae10-68f135cf6e26",
    "names": ["Jared Gordon", "Melquizael Costa"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-ufc-334-official-scorecard-gordon-vs-cosa.jpg?itok=ElkRcbel",
    "judges": [{"name": "Mike Bell", "rounds": [[9, 10], [10, 9], [9, 10]], "total": [28, 29]}, {"name": "David Bruce", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}, {"name": "Chris Lee", "rounds": [[9, 10], [10, 9], [9, 10]], "total": [28, 29]}]
  },
  "ufc:ufc-334:5": {
    "date": "2026-11-14",
    "red": "685159b0-cc61-41cd-a3e8-81de00dad787",
    "blue": "f6417eab-58e9-4fe0-ad1e-7749c683f8ef",
    "names": ["Donte Johnson", "Cesar Almeida"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-johnson-vs-almeida.jpg?itok=7uwA0xzB",
    "judges": [{"name": "Chris Bolinski", "rounds": [], "total": null}, {"name": "Adrian Castro", "rounds": [], "total": null}, {"name": "Marcel Varela", "rounds": [], "total": null}]
  },
  "ufc:ufc-334:6": {
    "date": "2026-11-14",
    "red": "00187e84-5d92-4463-b6dd-3f547b931666",
    "blue": "d4f18bcd-d1e3-4b53-8627-856a53ecc75e",
    "names": ["Jim Miller", "Terrance McKinney"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-ufc-334-official-scorecard-miller-vs-mckinney.jpg?itok=xnW90MiX",
    "judges": [{"name": "Eric Colon", "rounds": [], "total": null}, {"name": "Sal D'Amato", "rounds": [], "total": null}, {"name": "Darryl Porter", "rounds": [], "total": null}]
  },
  "ufc:ufc-334:7": {
    "date": "2026-11-14",
    "red": "7923c85f-e155-4a75-8252-a17ba7478a10",
    "blue": "9dc383ea-3472-49d0-ae18-c8bca9458b69",
    "names": ["Drew Dober", "Chris Duncan"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-dober-vs-duncan.jpg?itok=qjBGs6GH",
    "judges": [{"name": "David Bruce", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}, {"name": "Adrian Castro", "rounds": [[9, 10], [9, 10], [9, 10]], "total": [27, 30]}, {"name": "Chris Lee", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}]
  },
  "ufc:ufc-334:9": {
    "date": "2026-11-14",
    "red": "b032af17-aa8a-43a8-8217-d9476037474e",
    "blue": "805d2cd2-8e05-411a-967f-64f46c486dc1",
    "names": ["Bilal Hasan", "Luis Gurule"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-hasan-vs-gurule.jpg?itok=LTmcQSiF",
    "judges": [{"name": "Chris Bolinski", "rounds": [[10, 9], [10, 9], [9, 10]], "total": [29, 28]}, {"name": "Eric Colon", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Darryl Porter", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}]
  },
  "ufc:ufc-334:10": {
    "date": "2026-11-14",
    "red": "5bf1b426-aba4-4923-92f9-f94f6b2a0e6f",
    "blue": "8337f913-628e-4038-b853-4c8cbfaf2e1b",
    "names": ["Uros Medic", "Kevin Holland"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-medic-vs-holland.jpg?itok=sSR2udmu",
    "judges": [{"name": "Mike Bell", "rounds": [[9, 10], [9, 9], [10, 9]], "total": [28, 28]}, {"name": "David Bruce", "rounds": [[10, 9], [9, 9], [10, 9]], "total": [29, 27]}, {"name": "Chris Lee", "rounds": [[9, 10], [9, 9], [10, 9]], "total": [28, 28]}],
    "deductions": [{"round": 2, "corner": "red", "points": 1}]
  },
  "ufc:ufc-334:11": {
    "date": "2026-11-14",
    "red": "b30dead6-00c2-46f2-801e-1eb770599133",
    "blue": "a2f4ecf9-93d1-4f07-9776-e50f0e811cea",
    "names": ["Caio Borralho", "Yousri Belgaroui"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-borralho-vs-belgaroui.jpg?itok=htAI-oxq",
    "judges": [{"name": "Adrian Castro", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Sal D'Amato", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Marcel Varela", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}]
  },
  "ufc:ufc-334:12": {
    "date": "2026-11-14",
    "red": "222bd270-33df-4874-a9f8-283cd8503315",
    "blue": "c136ba19-7324-498a-8539-a2bcc5d309ce",
    "names": ["Kayla Harrison", "Amanda Nunes"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-harrison-vs-nunes.jpg?itok=9fJ94Z-A",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Chris Bolinski", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Eric Colon", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}]
  },
  "ufc:ufc-334:13": {
    "date": "2026-11-14",
    "red": "c99a0733-de10-41a0-9e32-c0df4f214cef",
    "blue": "ec2af54f-5fee-42f6-932a-7f8c9295c16b",
    "names": ["Ciryl Gane", "Josh Hokit"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/111426-official-scorecard-gane-vs-hokit.jpg?itok=2Tj-Q9LB",
    "judges": [{"name": "Adrian Castro", "rounds": [[10, 9], [9, 10], [9, 10], [10, 9], [10, 9]], "total": [48, 47]}, {"name": "Sal D'Amato", "rounds": [[9, 10], [10, 9], [9, 10], [10, 9], [10, 9]], "total": [48, 47]}, {"name": "Chris Lee", "rounds": [[9, 10], [10, 9], [9, 10], [10, 9], [10, 9]], "total": [48, 47]}]
  },
  "kaggle_ufc_1994_2026:998bde5639c61adb": {
    "date": "2024-10-12",
    "red": "bf5effa9-3d9e-4ce4-a6c4-4519562b5678",
    "blue": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "names": ["Brandon Royval", "Tatsuro Taira"],
    "source": "https://ufc.com/images/styles/inline/s3/2024-10/Screenshot%202024-10-12%20at%206.57.26%E2%80%AFPM.png?itok=6tvT6gMS",
    "judges": [{"name": "Sal D'Amato", "rounds": [[9, 10], [9, 10], [10, 9], [9, 10], [10, 9]], "total": [47, 48]}, {"name": "Chris Lee", "rounds": [[10, 9], [9, 10], [10, 9], [9, 10], [10, 9]], "total": [48, 47]}, {"name": "Ron McCarthy", "rounds": [[10, 9], [9, 10], [10, 9], [9, 10], [10, 9]], "total": [48, 47]}]
  },
  "cito:fight-night-november-07-2026-jonny-parsons-jose-henrique": {
    "date": "2026-11-07",
    "red": "fac7aee6-3ae8-4478-9941-2f77c6763a2e",
    "blue": "c9487215-6157-4d6d-8e6d-715f9b13da0d",
    "names": ["Jonny Parsons", "Jose Souza"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-johnny-parsons-jose-souza-official-scorecards.jpg?itok=ffn0rWHP",
    "judges": [{"name": "Chris Flores", "rounds": [], "total": null}, {"name": "Ron McCarthy", "rounds": [], "total": null}, {"name": "Mark Smith", "rounds": [], "total": null}]
  },
  "cito:fight-night-november-07-2026-seokhyeon-ko-wellington-turman": {
    "date": "2026-11-07",
    "red": "980b5620-7ee1-46fa-a87f-53906cf3789c",
    "blue": "7c6dc25b-7fd0-4978-9d72-b3d8e46e2542",
    "names": ["Seokhyeon Ko", "Wellington Turman"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-seokhyeon-ko-wellington-turman-official-scorecards.jpg?itok=WtZQ6ycC",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Sal D'Amato", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "Ron McCarthy", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}]
  },
  "cito:fight-night-november-07-2026-andre-petroski-mantas-kondratavicius": {
    "date": "2026-11-07",
    "red": "d714fa75-e560-451d-9c52-8a40505b8f81",
    "blue": "f5e27ce3-e072-4f6b-b243-9c5439ef2977",
    "names": ["Mantas Kondratavicius", "Andre Petroski"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-mantas-kondratavicius-andre-petroski-official-scorecards.jpg?itok=wt15hvZ5",
    "judges": [{"name": "Adalaide Byrd", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Eric Colon", "rounds": [[10, 9]], "total": [10, 9]}, {"name": "Junichiro Kamijo", "rounds": [[9, 10]], "total": [9, 10]}]
  },
  "cito:fight-night-november-07-2026-austin-bashi-carlos-calderon": {
    "date": "2026-11-07",
    "red": "6f093226-c006-40a0-a694-0d34ea396941",
    "blue": "a89f8461-8fde-476a-955d-32f58b971049",
    "names": ["Austin Bashi", "Carlos Calderon"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-austin-bashi-carlos-calderon-official-scorecards.jpg?itok=c5qXv1nj",
    "judges": [{"name": "Mike Bell", "rounds": [], "total": null}, {"name": "Chris Flores", "rounds": [], "total": null}, {"name": "David Lethaby", "rounds": [], "total": null}]
  },
  "cito:fight-night-november-07-2026-jose-delano-murtazali-magomedov": {
    "date": "2026-11-07",
    "red": "5ba94cb0-7d50-480f-ac35-32b951b3e25c",
    "blue": "91d58ecd-8b2c-4c27-961f-be3a1194d215",
    "names": ["Jose Delano", "Murtazali Magomedov"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-jose-delano-murtazali-magomedov-official-scorecards.jpg?itok=fIt6nl_a",
    "judges": [{"name": "Adalaide Byrd", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "Eric Colon", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}, {"name": "David Lethaby", "rounds": [[10, 9], [9, 10], [9, 10]], "total": [28, 29]}]
  },
  "cito:fight-night-november-07-2026-gabriella-fernandes-karine-silva": {
    "date": "2026-11-07",
    "red": "2bb16d53-710b-40a2-bfc7-c5e242c4b928",
    "blue": "3c6125f9-ef17-4db4-bc2e-d3d0c2335a02",
    "names": ["Karine Silva", "Gabriella Fernandes"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-karine-silva-gabriella-fernandes-official-scorecards.jpg?itok=4TBUQ4e7",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9], [9, 10], [10, 9]], "total": [29, 28]}, {"name": "Eric Colon", "rounds": [[10, 9], [9, 10], [10, 9]], "total": [29, 28]}, {"name": "Sal D'Amato", "rounds": [[10, 9], [9, 10], [10, 9]], "total": [29, 28]}]
  },
  "cito:fight-night-november-07-2026-gabriel-lorenco-thomas-petersen": {
    "date": "2026-11-07",
    "red": "083319ae-9815-4c20-9731-5cf60a01396b",
    "blue": "3c76e3d3-ded4-43bb-bd8d-202e5c16cc67",
    "names": ["Gabriel Lorenco", "Thomas Petersen"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-gabriel-lorenco-thomas-petersen-official-scorecards.jpg?itok=DipowJwL",
    "judges": [{"name": "Adalaide Byrd", "rounds": [[10, 9], [9, 10]], "total": [19, 19]}, {"name": "Sal D'Amato", "rounds": [[10, 8], [9, 10]], "total": [19, 18]}, {"name": "Chris Lee", "rounds": [[10, 8], [9, 10]], "total": [19, 18]}]
  },
  "cito:fight-night-november-07-2026-keiichiro-nakamura-0-ollie-schmid": {
    "date": "2026-11-07",
    "red": "def26caa-7e4c-46f6-996c-ab249edb532b",
    "blue": "8921a07e-aed7-4854-ae5b-1d2bf6882af3",
    "names": ["Keiichiro Nakamura", "Ollie Schmid"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-keiichiro-nakamura-ollie-schmid-official-scorecards.jpg?itok=mK7_T0LD",
    "judges": [{"name": "Chris Flores", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}, {"name": "Chris Lee", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}, {"name": "Ron McCarthy", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}]
  },
  "cito:fight-night-november-07-2026-marcos-degli-mitch-raposo": {
    "date": "2026-11-07",
    "red": "71551491-a63a-42db-b212-abe231fea75a",
    "blue": "99177fcf-6238-4a95-9dea-19d445dfeba6",
    "names": ["Mitch Raposo", "Marcos Degli"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-mitch-raposo-marcos-degli-official-scorecards.jpg?itok=a2eQ63cb",
    "judges": [{"name": "David Lethaby", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}, {"name": "Ron McCarthy", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}, {"name": "Mark Smith", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}]
  },
  "cito:fight-night-november-07-2026-nina-milosevic-priscila-cachoeira": {
    "date": "2026-11-07",
    "red": "e80adc3c-1dd3-4dc5-b5d5-f645dd778338",
    "blue": "0f342172-0296-46aa-9bb7-85b1a80f013d",
    "names": ["Priscila Cachoeira", "Nina Milosevic"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-priscila-cachoeira-nina-milosevic-official-scorecards.jpg?itok=Pa0uosAH",
    "judges": [{"name": "Sal D'Amato", "rounds": [[8, 10]], "total": [8, 10]}, {"name": "Junichiro Kamijo", "rounds": [[8, 10]], "total": [8, 10]}, {"name": "Ron McCarthy", "rounds": [[9, 10]], "total": [9, 10]}]
  },
  "cito:fight-night-november-07-2026-davey-grant-elijah-smith": {
    "date": "2026-11-07",
    "red": "5e38da54-bab8-47e8-a2c2-a76c70498683",
    "blue": "25bc1934-fb31-4526-b38a-56a2dcbf66fb",
    "names": ["Davey Grant", "Elijah Smith"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-davey-grant-elijah-smith-official-scorecards.jpg?itok=HpmKtT-_",
    "judges": [{"name": "Mike Bell", "rounds": [], "total": null}, {"name": "Sal D'Amato", "rounds": [], "total": null}, {"name": "Junichiro Kamijo", "rounds": [], "total": null}]
  },
  "cito:fight-night-november-07-2026-tatiana-suarez-virna-jandiroba": {
    "date": "2026-11-07",
    "red": "f0637c92-8c73-4480-99b3-08c353566f23",
    "blue": "8a218fc2-524a-481d-bc98-3374924aabd4",
    "names": ["Tatiana Suarez", "Virna Jandiroba"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-tatiana-suarez-virna-jandiroba-official-scorecards.jpg?itok=G3xQuSVx",
    "judges": [{"name": "Eric Colon", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}, {"name": "David Lethaby", "rounds": [[9, 10], [10, 9], [10, 9]], "total": [29, 28]}, {"name": "Ron McCarthy", "rounds": [[10, 9], [10, 9], [10, 9]], "total": [30, 27]}]
  },
  "cito:fight-night-november-07-2026-johnny-walker-waldo-cortes-acosta": {
    "date": "2026-11-07",
    "red": "ae100c94-3008-43fc-a9fd-1dd221567115",
    "blue": "ee6d3315-2568-47cc-9880-c59c0364cb22",
    "names": ["Waldo Cortes Acosta", "Johnny Walker"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-waldo-cortes-acosta-johnny-walker-official-scorecards.jpg?itok=K8KrH--v",
    "judges": [{"name": "Mike Bell", "rounds": [[10, 9], [10, 9]], "total": [20, 18]}, {"name": "Sal D'Amato", "rounds": [[10, 9], [10, 9]], "total": [20, 18]}, {"name": "Chris Lee", "rounds": [[9, 10], [10, 9]], "total": [19, 19]}]
  },
  "cito:fight-night-november-07-2026-billy-elekana-lucas-fernando": {
    "date": "2026-11-07",
    "red": "4c3c1cbc-c326-4c35-b0db-046bea01a9f0",
    "blue": "e2a04d57-e951-4163-8ced-dc57a8b81047",
    "names": ["Billy Elekana", "Lucas Fernando"],
    "source": "https://ufc.com/images/styles/inline/s3/2026-11/110726-billy-elekana-lucas-fernando-official-scorecards.jpg?itok=eU4QDDV1",
    "judges": [{"name": "Eric Colon", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}, {"name": "Chris Lee", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}, {"name": "David Lethaby", "rounds": [[9, 10], [9, 10], [10, 9]], "total": [28, 29]}]
  },
  "kaggle_ufc_1994_2026:a26ca06cce403ce2": {
    "date": "2023-02-04",
    "red": "b43fda44-3d56-40d4-bb1b-1644586119fb",
    "blue": "63d7bcc4-f7a8-4080-8159-02f67c3be7c5",
    "names": ["Tatsuro Taira", "Jesus Aguilar"],
    "source": "https://ufc.com/images/styles/inline/s3/2023-02/02042023-Taira-vs-Aguilar.jpeg?itok=bfGlgavl",
    "judges": [{"name": "Eric Colon", "rounds": [], "total": null}, {"name": "Jacob Montalvo", "rounds": [], "total": null}, {"name": "Adalaide Byrd", "rounds": [], "total": null}]
  }
};

function officialInjuryNote(report){
  const rows=report.window?report.history.slice(0,report.window):report.history;
  if(!rows.some(f=>f.fight_id==='kaggle_ufc_1994_2026:dfa692db6d39330c'))return null;
  return h('p',{class:'sk-fine'},'Van–Pantoja I counts as a KO/TKO win for Van. Pantoja injured his elbow during the stoppage. ',
    h('a',{href:'https://www.ufc.com/news/flyweight-champion-joshua-van-set-rematch-alexandre-pantoja-cryptocom-ufc-331',target:'_blank',rel:'noopener noreferrer',text:'UFC account ↗'}));
}

function coversFullStatsArchive(before,window){
  if(Number(window)!==0)return false;
  const latest=state.meta?.latest_bout;
  return latest?before>latest:before===localToday();
}

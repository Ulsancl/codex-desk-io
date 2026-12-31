"""Validate durable batch counts, without treating a record as evidence of document content."""
from __future__ import annotations
import re
from local_files import require

HEX=re.compile(r'[a-f0-9]{64}')
TOKEN=re.compile(r'[a-f0-9]{16}')
STAGES=frozenset({'ready','opening','active','writing','saving','committed','restarting','stopped','complete'})
REQUIRED=frozenset({'generation','committed','attempted','restarts','saves','writes','lost'})
OPTIONAL=frozenset({'exits','abandoned_saves','transfers','closed_generation','editor_handoffs','retained',
                    'handoff_attempts','observed','confirmed_unsaved','unconfirmed','recovered_save',
                    'opening_rechecks'})
ALLOWED=REQUIRED|OPTIONAL|{'schema','job','stage','token','sha','abandoned_copy'}
MAX_GENERATION=999
INVALID='INVALID_CHECKPOINT'


def validate(s,signature,count,every):
    require(type(s) is dict and type(s.get('schema')) is int and s['schema']==1 and s.get('job')==signature
            and type(s.get('stage')) is str and s['stage'] in STAGES and type(s.get('token')) is str
            and TOKEN.fullmatch(s['token']),'BATCH_SCOPE_CHANGED')
    require(REQUIRED<=s.keys()<=ALLOWED and type(s.get('sha')) is str and HEX.fullmatch(s['sha'])
            and all(type(s[k]) is int and 0<=s[k]<=1000000 for k in (REQUIRED|OPTIONAL)&s.keys()),INVALID)
    stage=s['stage']
    gen=s['generation']
    a,b=s['committed'],s['attempted']
    observed=s.get('observed',a)
    saves=s['saves']
    lost=s['lost']
    writes=s['writes']
    require(gen<=MAX_GENERATION and (stage=='ready')==(gen==0)
            and 0<=a<=observed<=b<=count and b-a<=every,INVALID)
    if not gen:
        require(not any(s.get(key,0) for key in REQUIRED|OPTIONAL) and 'abandoned_copy' not in s,INVALID)
        return
    # One request can be interrupted halfway through one save interval per opening.
    # A transfer may contain multiple locations. A save never confirms zero new locations.
    lost_generations=gen-int(stage not in ('restarting','stopped'))
    require(writes==b+lost and lost<=lost_generations*every and saves<=a<=saves*every
            and s.get('confirmed_unsaved',0)+s.get('unconfirmed',0)<=lost,INVALID)
    if 'transfers' in s:require(s['transfers']<=writes<=s['transfers']*every,INVALID)
    if stage in ('writing','saving'):
        require(b>a,INVALID)
        if stage=='saving' and 'observed' in s:require(observed==b,INVALID)
    elif stage!='stopped':require(b==a,INVALID)
    if stage=='complete':require(a==count,INVALID)
    if stage=='committed':require(a>0,INVALID)
    if stage=='opening':require(a<count,INVALID)
    closed=s.get('closed_generation',0)
    if closed:require(closed==gen and a==count and stage in ('committed','restarting','complete'),INVALID)
    exits=s.get('exits',s['restarts'])
    # An exit at the last save can leave nothing to reopen. A manual resume may
    # create an extra generation without an abnormal process exit.
    require(s['restarts']<=exits<=gen and exits-s['restarts']<=int(a==count)
            and s['restarts']<=lost_generations and s.get('abandoned_saves',0)<=s['restarts'],INVALID)
    if 'abandoned_copy' in s:
        marker=s['abandoned_copy']
        require(stage=='restarting' and a<count and s.get('abandoned_saves',0)>0
                and type(marker) is str and (marker=='missing' or HEX.fullmatch(marker))
                and marker!=s['sha'],INVALID)
    # Early records predate handoff_attempts, observed and the split of lost locations.
    handoffs=s.get('editor_handoffs',0)
    attempts=s.get('handoff_attempts',handoffs)
    recovered=s.get('recovered_save',0)
    kept=s.get('retained',0)
    require(handoffs<=attempts<=1 and max(kept,recovered)<=min(a,every*handoffs)
            and not (kept and recovered) and (not recovered or s.get('handoff_attempts')==1),INVALID)

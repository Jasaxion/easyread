"""Small opt-in polling projections; never a source of runtime ownership."""


def release_confirmed(record):
    return bool(record.get('engine') == 'pi' and record.get('generation')
                and record.get('runtime_released_generation') == record['generation'])


def list_summary(summary):
    # The dropdown needs counts, not bodies/attachments of up to 64 receipts.
    return {key: value for key, value in summary.items() if key != 'pending_inputs'}


def idle_update(record, after, page, terminal_open):
    # State-only changes advance the journal too. A cursor alone is insufficient
    # for live terminal ownership, which must still be returned on every poll.
    after = int(after)
    if page['next_cursor'] > record['cursor']:
        return {**page, 'reset': True}
    if after != record['cursor'] or page.get('reset') or page.get('has_more'):
        return None
    if page['next_cursor'] != after or page.get('messages') or page.get('events'):
        return {**page, 'reset': True}
    return {**page, 'unchanged': True,
            'session': {'id': record['id'], 'terminal_open': terminal_open}}

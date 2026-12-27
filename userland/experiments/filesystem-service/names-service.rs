// SPDX-License-Identifier: BSD-2-Clause
//! AF05 names borrow the existing bulk scratch; never retain client buffers.
use super::*;
#[cfg(fs_directory_contexts)]
#[path = "directory-context-service.rs"]
mod directory_context_service;
#[cfg(fs_metadata)]
#[path = "metadata-service.rs"]
mod metadata_service;
#[cfg(fs_package_query)]
#[path = "query-directory-service.rs"]
mod query_directory_service;

#[cfg(fs_visible_roles)]
fn visible_request<B: Backend, C: Clock>(
    binding: &Binding, home: Option<Entry>, owner: &mut Owner<B, C>,
    raw: &Message, body: &mut [u8; MAX_READ],
) -> Result<Message, Error> {
    if raw[..8] != MAGIC[..] || word(raw, 1) != 20 || raw[40..].iter().any(|b| *b != 0) {
        return Err(Error::Invalid);
    }
    if word(raw, 2) != binding.epoch {
        return Err(Error::Stale);
    }
    let role = word(raw, 3);
    let offset = word(raw, 4);
    let config_role = if cfg!(native_desktop_network) {
        if cfg!(native_desktop_personal) { 10 } else { 0 }
    } else { 7 };
    let count = if config_role != 0 && role == config_role {
        owner.personal_read(binding.peer, binding.attachment.session,
            home.ok_or(Error::Denied)?.handle, offset, body)?
    } else {
        owner.visible_read(binding.peer, binding.attachment.session,
            binding.attachment.root.handle, role, offset, body)?
    };
    let mut reply = message(binding.epoch, 0);
    put(&mut reply, 3, role);
    put(&mut reply, 4, offset);
    put(&mut reply, 5, count as u64);
    Ok(reply)
}

#[cfg(fs_package_import)]
fn import_header(binding: &Binding, raw: &Message) -> Result<usize, Error> {
    if raw[..8] != MAGIC[..] || raw[48..].iter().any(|v| *v != 0) {
        return Err(Error::Invalid);
    }
    if word(raw, 2) != binding.epoch { return Err(Error::Stale); }
    if word(raw, 1) == 16 {
        if word(raw, 5) != 0 { return Err(Error::Invalid); }
        return Ok(0);
    }
    let first = word(raw, 5) as u32 as usize;
    let second = (word(raw, 5) >> 32) as usize;
    if !(1..=255).contains(&first) || !(1..=255).contains(&second) {
        return Err(Error::Invalid);
    }
    Ok(8 + first + second)
}

#[cfg(fs_package_import)]
fn import_request<B: Backend, C: Clock>(binding: &Binding, owner: &mut Owner<B,C>,
    raw: &Message, body: &[u8;MAX_READ]) -> Result<Message,Error> {
    let handle = |id| binding.tokens.iter().flatten().find(|token|token.id==id)
        .map(|token|token.handle).ok_or(Error::Stale);
    let source = handle(word(raw,3))?;
    let completion = if word(raw,1)==16 {
        owner.import_mode(binding.peer,binding.attachment.session,source,word(raw,4))?
    } else {
        let first=word(raw,5) as u32 as usize;
        let second=(word(raw,5)>>32) as usize;
        let child=u64::from_le_bytes(body[..8].try_into().unwrap());
        if child==0 { return Err(Error::Invalid); }
        owner.import_rename(binding.peer,binding.attachment.session,(source,
            handle(word(raw,4))?),handle(child)?,&body[8..8+first],&body[8+first..8+first+second])?
    };
    let mut reply=message(binding.epoch,0);
    put(&mut reply,4,completion.txg);put(&mut reply,6,completion.state);Ok(reply)
}

#[cfg(all(fs_development, not(fs_installed_root)))]
fn truncate_request<B: Backend, C: Clock>(
    binding: &Binding,
    owner: &mut Owner<B, C>,
    raw: &Message,
) -> Result<Message, Error> {
    if raw[..8] != MAGIC[..] || word(raw, 1) != 19 || raw[32..].iter().any(|v| *v != 0) {
        return Err(Error::Invalid);
    }
    if word(raw, 2) != binding.epoch {
        return Err(Error::Stale);
    }
    let token = binding
        .tokens
        .iter()
        .flatten()
        .find(|token| token.id == word(raw, 3))
        .ok_or(Error::Stale)?;
    let completion = owner.truncate_home(binding.peer, binding.attachment.session, token.handle)?;
    let mut reply = message(binding.epoch, 0);
    put(&mut reply, 4, completion.txg);
    put(&mut reply, 6, completion.state);
    Ok(reply)
}

#[cfg(all(fs_development_make, not(fs_development_disk)))]
fn realtime_request<B: Backend, C: Clock>(
    binding: &Binding,
    owner: &mut Owner<B, C>,
    raw: &Message,
) -> Result<Message, Error> {
    if raw[..8] != MAGIC[..] || word(raw, 1) != 18
        || raw[24..].iter().any(|byte| *byte != 0)
    {
        return Err(Error::Invalid);
    }
    if word(raw, 2) != binding.epoch {
        return Err(Error::Stale);
    }
    let value = owner.realtime(binding.peer, binding.attachment.session)?;
    let mut reply = message(binding.epoch, 0);
    put(&mut reply, 3, value.seconds);
    put(&mut reply, 4, value.nanoseconds);
    Ok(reply)
}

pub(super) fn lengths(binding: &Binding, raw: &Message) -> Result<(usize, usize), Error> {
    if raw[..8] != MAGIC[..] || raw[48..].iter().any(|byte| *byte != 0) {
        return Err(Error::Invalid);
    }
    if word(raw, 2) != binding.epoch {
        return Err(Error::Stale);
    }
    let opcode = word(raw, 1);
    let first = word(raw, 5) as u32 as usize;
    let second = (word(raw, 5) >> 32) as usize;
    if first == 0
        || first > 255
        || second > 255
        || (opcode == 8) != (second != 0)
        || first.checked_add(second).is_none_or(|total| total > 510)
        || (opcode != 1 && word(raw, 4) != 0)
    {
        return Err(Error::Invalid);
    }
    Ok((first, second))
}

pub(super) fn request<B: Backend, C: Clock>(
    binding: &mut Binding,
    owner: &mut Owner<B, C>,
    raw: &Message,
    body: &[u8; MAX_READ],
    (first, second): (usize, usize),
) -> Result<Message, Error> {
    // Header and the complete padded body are validated by the sole caller.
    // Policy validates both lexical names before any provider effect.
    let handle = binding
        .tokens
        .iter()
        .flatten()
        .find(|token| token.id == word(raw, 3))
        .ok_or(Error::Stale)?
        .handle;
    let name = &body[..first];
    if word(raw, 1) == 1 {
        let bits = u8::try_from(word(raw, 4)).map_err(|_| Error::Invalid)?;
        let slot = binding
            .tokens
            .iter()
            .position(Option::is_none)
            .ok_or(Error::Full)?;
        let next = binding.next.checked_add(1).ok_or(Error::Full)?;
        let entry = owner.lookup(
            binding.peer,
            binding.attachment.session,
            handle,
            name,
            Rights::new(bits)?,
        )?;
        let id = binding.next;
        binding.next = next;
        binding.tokens[slot] = Some(Token {
            id,
            handle: entry.handle,
        });
        return Ok(binding.entry(id, entry));
    }
    let operation = match word(raw, 1) {
        #[cfg(fs_directories)]
        10 => filesystem_policy::Mutation::MakeDirectory(name),
        #[cfg(fs_directories)]
        11 => filesystem_policy::Mutation::RemoveDirectory(name),
        7 => filesystem_policy::Mutation::Create(name),
        8 => filesystem_policy::Mutation::Rename(name, &body[first..first + second]),
        9 => filesystem_policy::Mutation::Remove(name),
        _ => return Err(Error::Invalid),
    };
    let value = owner.namespace(binding.peer, binding.attachment.session, handle, operation)?;
    let mut reply = message(binding.epoch, 0);
    put(&mut reply, 4, value.txg);
    put(&mut reply, 6, value.state);
    Ok(reply)
}

/// AF05 loop; shares original checked data/frame helpers without changing AF04.
#[cfg(not(fs_home_wire))]
pub fn run<B: Backend, C: Clock, T: Channel>(
    owner: Owner<B, C>,
    channel: T,
    peer: u64,
    rights: Rights,
    epoch: u64,
) -> Report {
    run_bound(owner, channel, epoch, |owner| {
        Binding::new(owner, peer, rights, epoch).map(|binding| (binding, None))
    })
}

pub(crate) fn run_bound<B: Backend, C: Clock, T: Channel>(
    mut owner: impl core::borrow::BorrowMut<Owner<B, C>>,
    mut channel: T,
    epoch: u64,
    provision: impl FnOnce(&mut Owner<B, C>) -> Result<(Binding, Option<Entry>), Error>,
) -> Report {
    let owner = owner.borrow_mut();
    let mut ready = false;
    let mut requests = 0usize;
    let mut last_write = None;
    #[cfg(fs_package_import)]
    let mut observation = import_diagnostic::Observation::default();
    #[cfg(fs_package_import)]
    let mut removal = None;
    macro_rules! send_reply {
        ($value:expr) => {{
            let frame = $value;
            #[cfg(fs_package_import)]
            observation.reply(frame);
            let status = channel.send(frame);
            #[cfg(fs_package_import)]
            if status.is_ok() { observation.delivered(); }
            status
        }};
    }
    let mut body = [0; MAX_READ];
    let stop = (|| {
        let (mut binding, home) = match provision(owner) {
            Ok(value) => value,
            Err(error) => return Stop::Provision(error),
        };
        if let Err(code) = channel.send(&binding.entry(1, binding.attachment.root)) {
            return Stop::ReplyLost(code);
        }
        if let Some(home) = home {
            if let Err(code) = channel.send(&binding.entry(2, home)) {
                return Stop::ReplyLost(code);
            }
        }
        ready = true;
        let mut remaining = REQUESTS;
        loop {
            if remaining == 0 { break; }
            remaining -= 1;
            let mut raw = [0; FRAME];
            if let Err(code) = channel.receive(&mut raw) {
                return Stop::Receive(code);
            }
            let opcode = word(&raw, 1);
            #[cfg(fs_package_import)]
            {
                observation.received(opcode);
                removal = None;
            }
            let data = matches!(opcode, 2 | 5);
            let length = if data {
                match data_length(&binding, &raw) {
                    Ok(length) => length,
                    Err(error) => {
                        let rejection = failure(epoch, error);
                        if let Err(code) = send_reply!(&rejection) {
                            return Stop::ReplyLost(code);
                        }
                        return Stop::Receive(word(&rejection, 1) as i64);
                    }
                }
            } else if matches!(opcode, 1 | 3 | 4 | 6..=9)
                || (cfg!(fs_directories) && matches!(opcode, 10 | 11))
                || (cfg!(fs_metadata) && opcode == 12)
                || (cfg!(fs_directory_contexts) && matches!(opcode, 13 | 14))
                || (cfg!(fs_package_query) && opcode == 15)
                || (cfg!(fs_package_import) && matches!(opcode,16|17))
                || (cfg!(fs_visible_roles) && opcode == 20)
                || (cfg!(all(fs_development, not(fs_installed_root))) && opcode == 19)
                || (cfg!(all(fs_development_make, not(fs_development_disk))) && opcode == 18)
            {
                0
            } else {
                if let Err(code) = send_reply!(&failure(epoch, Error::Invalid)) {
                    return Stop::ReplyLost(code);
                }
                return Stop::Receive(-22);
            };
            let names = if matches!(opcode, 1 | 7..=9)
                || (cfg!(fs_directories) && matches!(opcode, 10 | 11))
            {
                match self::lengths(&binding, &raw) {
                    Ok(lengths) => Some(lengths),
                    Err(error) => {
                        let rejection = failure(epoch, error);
                        if let Err(code) = send_reply!(&rejection) {
                            return Stop::ReplyLost(code);
                        }
                        return Stop::Receive(word(&rejection, 1) as i64);
                    }
                }
            } else {
                None
            };
            if let Some((first, second)) = names {
                if let Err(code) = receive_body(&mut channel, &mut body, first + second) {
                    return Stop::Receive(code);
                }
            }
            if opcode == 5 {
                if let Err(code) = receive_body(&mut channel, &mut body, length) {
                    return Stop::Receive(code);
                }
            }
            #[cfg(fs_package_import)]
            if matches!(opcode,16|17) {
                let length=match import_header(&binding,&raw) {
                    Ok(length)=>length,
                    Err(error)=>{
                        let reply=failure(epoch,error);
                        if let Err(code)=send_reply!(&reply){return Stop::ReplyLost(code)}
                        return Stop::Receive(word(&reply,1) as i64)
                    }
                };
                if length!=0 {
                    if let Err(code)=receive_body(&mut channel,&mut body,length){return Stop::Receive(code)}
                }
            }
            // Check before provider effects; no report/counter can wrap even at
            // representation exhaustion in the separately selected runtime.
            requests = match requests.checked_add(1) {
                Some(value) => value,
                None => return Stop::Limit,
            };
            let before = owner.mutation_attempts();
            let reply = if cfg!(fs_package_import) && matches!(opcode,16|17) {
                #[cfg(fs_package_import)]
                { import_request(&binding,owner,&raw,&body).unwrap_or_else(|error|failure(epoch,error)) }
                #[cfg(not(fs_package_import))]
                { failure(epoch,Error::Invalid) }
            } else if cfg!(fs_visible_roles) && opcode == 20 {
                #[cfg(fs_visible_roles)]
                {
                    visible_request(&binding, home, owner, &raw, &mut body)
                        .unwrap_or_else(|error| failure(epoch, error))
                }
                #[cfg(not(fs_visible_roles))]
                { failure(epoch, Error::Invalid) }
            } else if cfg!(all(fs_development, not(fs_installed_root))) && opcode == 19 {
                #[cfg(all(fs_development, not(fs_installed_root)))]
                {
                    truncate_request(&binding, owner, &raw)
                        .unwrap_or_else(|error| failure(epoch, error))
                }
                #[cfg(not(all(fs_development, not(fs_installed_root))))]
                {
                    failure(epoch, Error::Invalid)
                }
            } else if cfg!(all(fs_development_make, not(fs_development_disk))) && opcode == 18 {
                #[cfg(all(fs_development_make, not(fs_development_disk)))]
                {
                    realtime_request(&binding, owner, &raw)
                        .unwrap_or_else(|error| failure(epoch, error))
                }
                #[cfg(not(all(fs_development_make, not(fs_development_disk))))]
                {
                    failure(epoch, Error::Invalid)
                }
            } else if cfg!(fs_package_query) && opcode == 15 {
                #[cfg(fs_package_query)]
                {
                    query_directory_service::request(&binding, owner, &raw, &mut body)
                        .unwrap_or_else(|error| failure(epoch, error))
                }
                #[cfg(not(fs_package_query))]
                {
                    failure(epoch, Error::Invalid)
                }
            } else if cfg!(fs_directory_contexts) && matches!(opcode, 13 | 14) {
                #[cfg(fs_directory_contexts)]
                {
                    directory_context_service::request(&mut binding, owner, &raw, &mut body)
                        .unwrap_or_else(|error| failure(epoch, error))
                }
                #[cfg(not(fs_directory_contexts))]
                {
                    failure(epoch, Error::Invalid)
                }
            } else if cfg!(fs_metadata) && opcode == 12 {
                #[cfg(fs_metadata)]
                {
                    metadata_service::request(&binding, owner, &raw, &mut body)
                        .unwrap_or_else(|error| failure(epoch, error))
                }
                #[cfg(not(fs_metadata))]
                {
                    failure(epoch, Error::Invalid)
                }
            } else if data {
                data_request(&binding, owner, &raw, &mut body, length)
                    .unwrap_or_else(|error| failure(epoch, error))
            } else {
                if let Some(lengths) = names {
                    let result = self::request(&mut binding, owner, &raw, &body, lengths);
                    #[cfg(fs_package_import)]
                    if filesystem_policy::IMPORT_PHASE == 4 && opcode == 11 {
                        removal = import_diagnostic::removal(owner.mutation_attempts(), &result);
                    }
                    result.unwrap_or_else(|error| failure(epoch, error))
                } else {
                    binding.request(owner, &raw)
                }
            };
            let dispatched = owner.mutation_attempts() != before;
            if dispatched
                || ((opcode == 5
                    || (7..=if cfg!(fs_directories) { 11 } else { 9 }).contains(&opcode))
                    && (word(&reply, 6) != 0 || word(&reply, 5) != 0))
            {
                last_write = Some(filesystem_policy::Completion {
                    error: (-(word(&reply, 1) as i64)) as i32,
                    txg: word(&reply, 4),
                    bytes_staged: word(&reply, 5),
                    state: word(&reply, 6),
                });
            }
            #[cfg(fs_af09_drain)]
            if binding.disconnected && word(&reply, 1) == 0 {
                if let Err(code) =
                    channel.af09_counts(owner.mutation_attempts() as u64, requests as u64)
                {
                    return Stop::ReplyLost(code);
                }
            }
            if let Err(code) = send_reply!(&reply) {
                return Stop::ReplyLost(code);
            }
            if (cfg!(fs_visible_roles) && opcode == 20 && word(&reply, 1) == 0)
                || (opcode == 2
                || (cfg!(fs_metadata) && opcode == 12)
                || (cfg!(fs_directory_contexts) && opcode == 14))
                || (cfg!(fs_package_query) && opcode == 15 && word(&reply, 1) == 0)
                    && word(&reply, 1) == 0
            {
                if let Err(code) = send_body(&mut channel, &body[..word(&reply, 5) as usize]) {
                    return Stop::ReplyLost(code);
                }
            }
            // The body starts clean. Read success can dirty only the requested
            // prefix, and close never borrows the body. Keep full error cleanup.
            match opcode {
                2 if word(&reply, 1) == 0 => body[..length].fill(0),
                3 => {}
                _ => body.fill(0),
            }
            if word(&reply, 1) != 0 && word(&reply, 6) != 0 {
                return Stop::Retired;
            }
            if owner.namespace_finished() {
                return if word(&reply, 1) == 0 {
                    Stop::NamespaceComplete
                } else {
                    Stop::Retired
                };
            }
            if binding.disconnected {
                return Stop::Disconnected;
            }
            #[cfg(fs_interactive)]
            if word(&reply, 1) == 0 {
                if owner.settle_interactive().is_err() { return Stop::Retired; }
                // A complete validated transaction owns no partial frame/body.
                remaining = REQUESTS;
            }
        }
        Stop::Limit
    })();
    body.fill(0);
    #[cfg(fs_home_native)]
    let mutation_attempts = owner.mutation_attempts();
    #[cfg(fs_package_import)]
    let diagnosed = if let Some(mut record) = observation.record(stop, requests, [0; 2], false) {
        if filesystem_policy::IMPORT_PHASE == 4 {
            if let Some(receipt) = removal {
                import_diagnostic::encode_removal(&mut record, receipt, requests);
            }
        }
        channel.failure_diagnostic(&record);
        true
    } else { false };
    owner.shutdown();
    let cleanup = channel.close();
    #[cfg(fs_package_import)]
    if !diagnosed {
        if let Some(record) = observation.record(stop, requests, cleanup, true) {
            channel.failure_diagnostic(&record);
        }
    }
    Report {
        stop,
        ready,
        requests,
        cleanup,
        last_write,
        #[cfg(fs_home_native)]
        mutation_attempts,
    }
}

#[cfg(all(test,fs_package_import))]
mod import_wire_tests {
    use super::*;
    struct Storage;
    impl Backend for Storage {
        fn root(&mut self)->Result<filesystem_policy::Node,Error>{Ok(filesystem_policy::Node::new(1,1,2,Kind::Directory))}
        fn lookup(&mut self,_:filesystem_policy::Node,_:&[u8])->Result<filesystem_policy::Node,Error>{panic!("unexpected lookup")}
        fn read(&mut self,_:filesystem_policy::Node,_:u64,_:&mut[u8])->Result<usize,Error>{panic!("unexpected read")}
        fn write(&mut self,_:filesystem_policy::Node,_:u64,_:&[u8],_:filesystem_policy::Utc)->Result<filesystem_policy::Completion,filesystem_policy::Lost>{panic!("unexpected write")}
        fn mutate(&mut self,_:filesystem_policy::Node,_:filesystem_policy::Namespace<'_>,_:filesystem_policy::Utc)->Result<filesystem_policy::Completion,filesystem_policy::Lost>{panic!("unexpected mutation")}
    }
    struct Time;
    impl Clock for Time {fn utc(&mut self)->Result<filesystem_policy::Utc,Error>{panic!("unexpected clock")}}
    struct Frames { first:Message }
    impl Channel for Frames {
        fn receive(&mut self,raw:&mut Message)->Result<(),i64>{*raw=self.first;Ok(())}
        fn send(&mut self,_:&Message)->Result<(),i64>{Ok(())}
        fn close(&mut self)->[i64;2]{[0,0]}
    }
    #[derive(Default)]
    struct DiagnosticCapture {
        records: std::vec::Vec<([u8; import_diagnostic::BYTES], bool, bool)>,
        closed: bool,
    }
    struct DiagnosticStorage(std::rc::Rc<std::cell::Cell<bool>>);
    impl Drop for DiagnosticStorage {
        fn drop(&mut self) { self.0.set(true); }
    }
    impl Backend for DiagnosticStorage {
        fn root(&mut self)->Result<filesystem_policy::Node,Error>{Storage.root()}
        fn lookup(&mut self,n:filesystem_policy::Node,p:&[u8])->Result<filesystem_policy::Node,Error>{Storage.lookup(n,p)}
        fn read(&mut self,n:filesystem_policy::Node,o:u64,b:&mut[u8])->Result<usize,Error>{Storage.read(n,o,b)}
        fn write(&mut self,n:filesystem_policy::Node,o:u64,b:&[u8],t:filesystem_policy::Utc)->Result<filesystem_policy::Completion,filesystem_policy::Lost>{Storage.write(n,o,b,t)}
        fn mutate(&mut self,n:filesystem_policy::Node,p:filesystem_policy::Namespace<'_>,t:filesystem_policy::Utc)->Result<filesystem_policy::Completion,filesystem_policy::Lost>{Storage.mutate(n,p,t)}
    }
    struct DiagnosticFrames {
        input: std::collections::VecDeque<Message>,
        sent: usize,
        fail_send: Option<usize>,
        cleanup: [i64; 2],
        dropped: std::rc::Rc<std::cell::Cell<bool>>,
        capture: std::rc::Rc<std::cell::RefCell<DiagnosticCapture>>,
    }
    impl Channel for DiagnosticFrames {
        fn receive(&mut self,raw:&mut Message)->Result<(),i64>{
            *raw=self.input.pop_front().ok_or(-32)?;Ok(())
        }
        fn send(&mut self,_:&Message)->Result<(),i64>{
            self.sent+=1;if self.fail_send==Some(self.sent){Err(-77)}else{Ok(())}
        }
        fn close(&mut self)->[i64;2]{
            assert!(self.dropped.get());self.capture.borrow_mut().closed=true;self.cleanup
        }
        fn failure_diagnostic(&mut self,record:&[u8;import_diagnostic::BYTES]){
            let mut capture=self.capture.borrow_mut();let closed=capture.closed;
            capture.records.push((*record,self.dropped.get(),closed));
        }
    }
    #[test]
    fn import_diagnostic_actual_server_captures_cause_before_owner_and_channel_cleanup(){
        for lost_reply in [false,true] {
            let dropped=std::rc::Rc::new(std::cell::Cell::new(false));
            let capture=std::rc::Rc::new(std::cell::RefCell::new(DiagnosticCapture::default()));
            let mut stat=message(9,6);put(&mut stat,3,1);
            let mut create=message(9,7);put(&mut create,3,1);put(&mut create,5,3);
            let frames=DiagnosticFrames{input:[stat,create].into_iter().collect(),sent:0,
                fail_send:lost_reply.then_some(2),cleanup:[0,0],dropped:dropped.clone(),capture:capture.clone()};
            let mut owner=Owner::new(DiagnosticStorage(dropped.clone()),Time,1).unwrap();
            let report=run_bound(&mut owner,frames,9,|owner|{
                Binding::new(owner,7,Rights::ALL,9).map(|binding|(binding,None))
            });
            assert_eq!(report.requests,1);
            assert_eq!(report.stop,if lost_reply{Stop::ReplyLost(-77)}else{Stop::Receive(-32)});
            assert_eq!(report.cleanup,[0,0]);assert!(dropped.get());
            let capture=capture.borrow();assert!(capture.closed);assert_eq!(capture.records.len(),1);
            let (record,owner_closed,channel_closed)=capture.records[0];
            assert!(!owner_closed&&!channel_closed);
            assert_eq!(record[2],if lost_reply{2}else{1});
            assert_eq!(record[3],if lost_reply{1|2|4}else{1|2|8});
            assert_eq!(u64::from_le_bytes(record[16..24].try_into().unwrap()),if lost_reply{6}else{7});
            assert_eq!(i64::from_le_bytes(record[24..32].try_into().unwrap()),0);
        }
    }
    #[test]
    fn import_diagnostic_removal_error_survives_truncated_output_only_for_current_phase4_request() {
        for next in [false, true] {
            let dropped = std::rc::Rc::new(std::cell::Cell::new(false));
            let capture = std::rc::Rc::new(std::cell::RefCell::new(DiagnosticCapture::default()));
            let mut remove = message(9, 11);
            put(&mut remove, 3, 1);
            put(&mut remove, 5, 1);
            let mut name = [0; FRAME];
            name[0] = b'd';
            let mut input = std::collections::VecDeque::from([remove, name]);
            if next {
                let mut stat = message(9, 6);
                put(&mut stat, 3, 1);
                input.push_back(stat);
            }
            let frames = DiagnosticFrames { input, sent: 0, fail_send: None, cleanup: [0; 2],
                dropped: dropped.clone(), capture: capture.clone() };
            let mut owner = Owner::new(DiagnosticStorage(dropped), Time, 1).unwrap();
            let report = run_bound(&mut owner, frames, 9, |owner| {
                Binding::new(owner, 7, Rights::ALL, 9).map(|binding| (binding, None))
            });
            assert_eq!(report.stop, Stop::Receive(-32));
            let capture = capture.borrow();
            assert_eq!(capture.records.len(), 1);
            let (record, _, _) = capture.records[0];
            if filesystem_policy::IMPORT_PHASE == 4 && !next {
                assert_eq!(&record[..8], &[0xd9, 2, 1, 15, 0, 3, 1, 0]);
                assert_eq!(u64::from_le_bytes(record[16..24].try_into().unwrap()), 11);
                assert_eq!(i64::from_le_bytes(record[24..32].try_into().unwrap()), -13);
            } else {
                assert_eq!(record[1], 1);
            }
        }
    }
    #[cfg(fs_package_hash_cold)]
    #[test]
    fn import_diagnostic_clean_shutdown_is_silent_but_close_error_is_post_cleanup(){
        for error in [0,-9] {
            let dropped=std::rc::Rc::new(std::cell::Cell::new(false));
            let capture=std::rc::Rc::new(std::cell::RefCell::new(DiagnosticCapture::default()));
            let frames=DiagnosticFrames{input:[message(9,4)].into_iter().collect(),sent:0,
                fail_send:None,cleanup:[error,0],dropped:dropped.clone(),capture:capture.clone()};
            let mut owner=Owner::new(DiagnosticStorage(dropped),Time,1).unwrap();
            let report=run_bound(&mut owner,frames,9,|owner|{
                Binding::new(owner,7,Rights::ALL,9).map(|binding|(binding,None))
            });
            assert_eq!(report.stop,Stop::Disconnected);assert_eq!(report.cleanup,[error,0]);
            let capture=capture.borrow();
            if error==0 {assert!(capture.records.is_empty());} else {
                assert_eq!(capture.records.len(),1);
                let(record,owner_closed,channel_closed)=capture.records[0];
                assert!(owner_closed&&channel_closed);assert_eq!(record[3],1|2|4|8|16);
                assert_eq!(i64::from_le_bytes(record[8..16].try_into().unwrap()),-9);
            }
        }
    }
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    #[test]
    fn development_realtime_authenticates_before_clock_and_checks_result() {
        use std::{cell::Cell, rc::Rc};
        struct ReadClock { value: Result<filesystem_policy::Utc, Error>, calls: Rc<Cell<usize>> }
        impl Clock for ReadClock {
            fn utc(&mut self) -> Result<filesystem_policy::Utc, Error> {
                self.calls.set(self.calls.get() + 1);
                self.value
            }
        }
        let calls = Rc::new(Cell::new(0));
        let clock = ReadClock { value: Ok(filesystem_policy::Utc { seconds: 42, nanoseconds: 999_999_999 }), calls: calls.clone() };
        let mut owner = Owner::new(Storage, clock, 1).unwrap();
        let binding = Binding::new(&mut owner, 7, Rights::ALL, 9).unwrap();
        let raw = message(9, 18);
        for at in 24..64 {
            let mut bad = raw;
            bad[at] = 1;
            assert_eq!(realtime_request(&binding, &mut owner, &bad), Err(Error::Invalid));
        }
        let mut bad = raw;
        bad[0] ^= 1;
        assert_eq!(realtime_request(&binding, &mut owner, &bad), Err(Error::Invalid));
        put(&mut bad, 0, word(&raw, 0));
        put(&mut bad, 2, 8);
        assert_eq!(realtime_request(&binding, &mut owner, &bad), Err(Error::Stale));
        assert_eq!(owner.realtime(8, binding.attachment.session), Err(Error::Denied));
        assert_eq!(calls.get(), 0);
        let reply = realtime_request(&binding, &mut owner, &raw).unwrap();
        let mut wanted = message(9, 0);
        put(&mut wanted, 3, 42);
        put(&mut wanted, 4, 999_999_999);
        assert_eq!(reply, wanted);
        assert_eq!(calls.get(), 1);
        owner.disconnect(binding.peer, binding.attachment.session).unwrap();
        assert_eq!(realtime_request(&binding, &mut owner, &raw), Err(Error::Stale));
        assert_eq!(calls.get(), 1);
        for value in [Err(Error::Clock),
            Ok(filesystem_policy::Utc { seconds: i64::MAX as u64 + 1, nanoseconds: 0 }),
            Ok(filesystem_policy::Utc { seconds: 1, nanoseconds: 1_000_000_000 })] {
            let mut owner = Owner::new(Storage, ReadClock { value, calls: calls.clone() }, 1).unwrap();
            let binding = Binding::new(&mut owner, 7, Rights::ALL, 9).unwrap();
            assert_eq!(realtime_request(&binding, &mut owner, &raw), Err(Error::Clock));
        }
    }
    #[test]
    fn development_realtime_server_admits_only_the_embedded_make_profile() {
        struct ReadClock;
        impl Clock for ReadClock {
            fn utc(&mut self) -> Result<filesystem_policy::Utc, Error> {
                assert!(cfg!(all(fs_development_make, not(fs_development_disk))));
                Ok(filesystem_policy::Utc { seconds: 42, nanoseconds: 123 })
            }
        }
        let capture = std::rc::Rc::new(std::cell::RefCell::new(std::vec::Vec::new()));
        struct ClockFrames { input: std::collections::VecDeque<Message>, capture: std::rc::Rc<std::cell::RefCell<std::vec::Vec<Message>>> }
        impl Channel for ClockFrames {
            fn receive(&mut self, out: &mut Message) -> Result<(), i64> { *out = self.input.pop_front().ok_or(-32)?; Ok(()) }
            fn send(&mut self, raw: &Message) -> Result<(), i64> { self.capture.borrow_mut().push(*raw); Ok(()) }
            fn close(&mut self) -> [i64; 2] { [0; 2] }
        }
        let mut owner = Owner::new(Storage, ReadClock, 1).unwrap();
        let frames = ClockFrames { input: [message(9, 18), message(9, 4)].into_iter().collect(), capture: capture.clone() };
        let report = run_bound(&mut owner, frames, 9, |owner| Binding::new(owner, 7, Rights::ALL, 9).map(|binding| (binding, None)));
        let selected = cfg!(all(fs_development_make, not(fs_development_disk)));
        assert_eq!(report.stop, if selected { Stop::Disconnected } else { Stop::Receive(-22) });
        let mut wanted = message(9, if selected { 0 } else { (-22i64) as u64 });
        if selected { put(&mut wanted, 3, 42); put(&mut wanted, 4, 123); }
        assert_eq!(capture.borrow()[1], wanted);
        assert_eq!(report.cleanup, [0; 2]);
    }
    #[cfg(all(fs_development, not(fs_installed_root)))]
    #[test]
    fn development_truncate_header_rejects_unchecked_fields_before_provider() {
        let mut owner = Owner::new(Storage, Time, 1).unwrap();
        let binding = Binding::new(&mut owner, 7, Rights::ALL, 9).unwrap();
        let mut valid = message(9, 19);
        put(&mut valid, 3, 1);
        // Token 1 is a directory, so a complete header reaches policy denial.
        assert!(truncate_request(&binding, &mut owner, &valid).is_err());
        for offset in 0..FRAME {
            let mut raw = valid;
            raw[offset] ^= 0x80;
            if (24..32).contains(&offset) { continue; }
            assert!(truncate_request(&binding, &mut owner, &raw).is_err());
            assert_eq!(owner.mutation_attempts(), 0);
        }
        put(&mut valid, 3, 0);
        assert_eq!(truncate_request(&binding, &mut owner, &valid), Err(Error::Stale));
        assert_eq!(owner.mutation_attempts(), 0);
    }
    #[test]
    fn development_truncate_operation_selection_consumes_no_body() {
        use std::{cell::RefCell, rc::Rc};
        struct Frames {
            input: std::collections::VecDeque<Message>,
            output: Rc<RefCell<std::vec::Vec<Message>>>,
        }
        impl Channel for Frames {
            fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
                *out = self.input.pop_front().ok_or(-32)?;
                Ok(())
            }
            fn send(&mut self, raw: &Message) -> Result<(), i64> {
                self.output.borrow_mut().push(*raw);
                Ok(())
            }
            fn close(&mut self) -> [i64; 2] { [0; 2] }
        }
        let mut owner = Owner::new(Storage, Time, 1).unwrap();
        let output = Rc::new(RefCell::new(std::vec::Vec::new()));
        // A foreign token must fail before provider, and must not consume the
        // following disconnect as a body frame or mutate the request ledger.
        let mut truncate = message(9, 19);
        put(&mut truncate, 3, u64::MAX);
        let frames = Frames { input: [truncate, message(9, 4)].into_iter().collect(), output: output.clone() };
        let report = run_bound(&mut owner, frames, 9, |owner| {
            Binding::new(owner, 7, Rights::ALL, 9).map(|b| (b, None))
        });
        let selected = cfg!(all(fs_development, not(fs_installed_root)));
        assert_eq!(report.stop, if selected { Stop::Disconnected } else { Stop::Receive(-22) });
        assert_eq!(report.requests, if selected { 2 } else { 0 });
        assert_eq!(word(&output.borrow()[1], 1) as i64, if selected { -9 } else { -22 });
        assert_eq!(report.cleanup, [0; 2]);
    }
    #[test]
    fn import_wire_header_and_padded_body_are_fail_closed(){
        let mut owner=Owner::new(Storage,Time,1).unwrap();
        let binding=Binding::new(&mut owner,7,Rights::ALL,9).unwrap();
        let mut raw=message(9,16);put(&mut raw,3,1);put(&mut raw,4,0o755);
        assert_eq!(import_header(&binding,&raw),Ok(0));
        put(&mut raw,5,1);assert_eq!(import_header(&binding,&raw),Err(Error::Invalid));
        let mut raw=message(9,17);put(&mut raw,3,1);put(&mut raw,4,2);put(&mut raw,5,3|(3<<32));
        assert_eq!(import_header(&binding,&raw),Ok(14));
        put(&mut raw,6,1);assert_eq!(import_header(&binding,&raw),Err(Error::Invalid));put(&mut raw,6,0);
        put(&mut raw,2,8);assert_eq!(import_header(&binding,&raw),Err(Error::Stale));put(&mut raw,2,9);
        let mut body=[0;MAX_READ];let mut frame=[0;FRAME];frame[..8].copy_from_slice(&3u64.to_le_bytes());frame[8..14].copy_from_slice(b"oldnew");
        assert_eq!(receive_body(&mut Frames{first:frame},&mut body,14),Ok(()));
        assert_eq!(import_request(&binding,&mut owner,&raw,&body),Err(Error::Stale));
        frame[14]=1;assert_eq!(receive_body(&mut Frames{first:frame},&mut body,14),Err(-22));assert!(body.iter().all(|v|*v==0));
    }
    #[cfg(fs_interactive)]
    #[test]
    fn interactive_server_accepts_more_than_trial_requests_and_closes_on_loss() {
        struct Repeated { left: usize, first: Message }
        impl Channel for Repeated {
            fn receive(&mut self, raw: &mut Message) -> Result<(), i64> {
                if self.left == 0 { return Err(-32); }
                self.left -= 1;
                *raw = self.first;
                Ok(())
            }
            fn send(&mut self, _: &Message) -> Result<(), i64> { Ok(()) }
            fn close(&mut self) -> [i64; 2] { [0; 2] }
        }
        let mut owner = Owner::new(Storage, Time, 1).unwrap();
        let mut request = message(9, 6);
        put(&mut request, 3, 1);
        let report = run_bound(&mut owner, Repeated { left: REQUESTS + 1, first: request }, 9, |owner| {
            Binding::new(owner, 7, Rights::ALL, 9).map(|binding| (binding, None))
        });
        assert_eq!(report.requests, REQUESTS + 1);
        assert_eq!(report.stop, Stop::Receive(-32));
        assert_eq!(report.cleanup, [0; 2]);
    }
    #[test]
    fn import_wire_actual_server_enforces_selected_complete_request_fence(){
        let expected=match filesystem_policy::IMPORT_PHASE {
            4 => if cfg!(fs_development_cc) { 16384 } else { 8192 },
            5 | 6 => 512,
            7 => 2048,
            _ => 256,
        };
        assert_eq!(REQUESTS,expected);
        let mut owner=Owner::new(Storage,Time,1).unwrap();
        let mut request=message(9,6);put(&mut request,3,1);
        let report=run_bound(&mut owner,Frames{first:request},9,|owner|{
            Binding::new(owner,7,Rights::ALL,9).map(|binding|(binding,None))
        });
        assert_eq!(report.requests,expected);assert_eq!(report.stop,Stop::Limit);
        assert!(report.ready);assert_eq!(report.mutation_attempts,0);assert_eq!(report.cleanup,[0,0]);
        assert!(matches!(owner.attach(7,Rights::ALL),Err(Error::Closed)));
    }
}

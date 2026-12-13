// SPDX-License-Identifier: BSD-2-Clause
//! Ordered policy for the single application and private IPv4 link of #205.
//! Input to the network owner only. A match never authenticates a caller,
//! establishes reply state, validates a frame or authorizes a handoff.

pub mod state;

use crate::ipv4::{LOCAL_IP, PEER_IP};
use core::net::{Ipv4Addr, SocketAddrV4};

pub const MAX_RULES: usize = 16;
const PEER_PORT: u16 = 42001;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Action {
    Deny,
    Allow,
}

/// Each direction and socket operation needs its own explicit permission.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Operation {
    TcpConnect,
    TcpTransmit,
    TcpReply,
    UdpBind,
    UdpSend,
    UdpTransmit,
    UdpReply,
    ArpRequest,
    ArpReply,
}

/// Addresses stay in local/peer order even on ingress.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Endpoints {
    Link {
        local: Ipv4Addr,
        peer: Ipv4Addr,
    },
    Bind(SocketAddrV4),
    Flow {
        local: SocketAddrV4,
        peer: SocketAddrV4,
    },
}

impl Operation {
    // The same finite domain bounds both wildcard matching and reachability.
    // None represents an ARP operation without transport ports.
    fn local_ports(self) -> &'static [Option<u16>] {
        match self {
            Self::TcpConnect | Self::TcpTransmit | Self::TcpReply => &[Some(42000), Some(42002)],
            Self::UdpBind | Self::UdpSend | Self::UdpTransmit | Self::UdpReply => &[Some(42000)],
            Self::ArpRequest | Self::ArpReply => &[None],
        }
    }

    fn accepts(self, endpoints: Endpoints, port: Option<u16>) -> bool {
        match (self, endpoints) {
            (Self::ArpRequest | Self::ArpReply, Endpoints::Link { local, peer }) => {
                local == LOCAL_IP && peer == PEER_IP
            }
            (Self::UdpBind, Endpoints::Bind(local)) => {
                *local.ip() == LOCAL_IP && Some(local.port()) == port
            }
            (
                Self::TcpConnect
                | Self::TcpTransmit
                | Self::TcpReply
                | Self::UdpSend
                | Self::UdpTransmit
                | Self::UdpReply,
                Endpoints::Flow { local, peer },
            ) => {
                *local.ip() == LOCAL_IP
                    && Some(local.port()) == port
                    && peer == SocketAddrV4::new(PEER_IP, PEER_PORT)
            }
            _ => false,
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Rule {
    pub id: u16,
    pub action: Action,
    pub operation: Operation,
    /// None covers every local port in the operation's domain. ARP requires None.
    pub local_port: Option<u16>,
}

impl Rule {
    fn matches(&self, operation: Operation, port: Option<u16>) -> bool {
        self.operation == operation && (self.local_port.is_none() || self.local_port == port)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Invalid {
    TooManyRules,
    ZeroId,
    DuplicateId(u16),
    InvalidPort(u16),
    Shadowed(u16),
}

/// A borrowed, immutable candidate. Validation cannot change the active policy.
#[derive(Debug)]
pub struct Policy<'a>(&'a [Rule]);

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Decision {
    pub action: Action,
    /// None identifies default denial, including out-of-profile endpoints.
    pub rule_id: Option<u16>,
}

impl<'a> Policy<'a> {
    pub fn validate(rules: &'a [Rule]) -> Result<Self, Invalid> {
        if rules.len() > MAX_RULES {
            return Err(Invalid::TooManyRules);
        }
        for (i, rule) in rules.iter().enumerate() {
            let earlier = &rules[..i];
            if rule.id == 0 {
                return Err(Invalid::ZeroId);
            }
            if earlier.iter().any(|r| r.id == rule.id) {
                return Err(Invalid::DuplicateId(rule.id));
            }
            let ports = rule.operation.local_ports();
            if rule.local_port.is_some() && !ports.contains(&rule.local_port) {
                return Err(Invalid::InvalidPort(rule.id));
            }
            // Two earlier exact rules can jointly hide a wildcard.
            if !ports.iter().any(|&port| {
                rule.matches(rule.operation, port)
                    && !earlier.iter().any(|r| r.matches(rule.operation, port))
            }) {
                return Err(Invalid::Shadowed(rule.id));
            }
        }
        Ok(Self(rules))
    }

    pub fn evaluate(&self, operation: Operation, endpoints: Endpoints) -> Decision {
        for &port in operation.local_ports() {
            if operation.accepts(endpoints, port)
                && let Some(rule) = self.0.iter().find(|r| r.matches(operation, port))
            {
                return Decision {
                    action: rule.action,
                    rule_id: Some(rule.id),
                };
            }
        }
        Decision {
            action: Action::Deny,
            rule_id: None,
        }
    }
}

#[cfg(test)]
mod tests;

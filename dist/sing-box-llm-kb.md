# sing-box 跨版本演进权威知识库 (1.8 → 1.15 reF1nd-testing-next)

> 文档基准：`reF1nd-testing-next` (`33ab127b4078`) | 锁定内核：`9199e4dae8c7` | 上游规则：`Repcz/Tool` (`9a6c692f5e13`) | 模板：`pk-box` (`36c23500896d`)

本知识库由 `build/extract_kb.py` 从上游官方文档 (`deprecated.zh.md`、`migration.zh.md`、`schema.json`) 与实战带注释模板 (`sources/pk-box`) 自动蒸馏生成，版本锚点取自 `.sync-meta.json` 与 `kernel.lock`，供 LLM / AI Skill / 自动化迁移器直接作为上下文使用。产物为确定性输出（不含生成时间戳），只在输入变化时更新。

## 1. 顶层 Schema 结构（1.15 唯一合法根字段）

根据最新同步的 `schema.json`（共包含 117 个类型定义），合法的顶层字段为以下 15 项（表格由 `schema.json` 的 `properties` 自动生成，不手工维护）：

| 顶层字段 | 用途说明 | 1.14 / 1.15 关键演进注意事项 |
| :--- | :--- | :--- |
| `$schema` | JSON Schema 声明 | 推荐指向 `https://raw.githubusercontent.com/reF1nd/sing-box/reF1nd-testing-next/docs/schema.json` |
| `certificate` | 顶层证书对象 **(1.12 新增)** | 替代入站 `tls.certificate` 内联写法；与 `certificate_providers` 二选一，动态签发走后者 |
| `certificate_providers` | 共享证书提供者 **(1.14 新增)** | 替代废弃的 `tls.acme` 内联配置 |
| `dns` | DNS 服务器与分流规则 | **已移除** `independent_cache`；旧版 `address` 字符串格式已彻底废弃，必须用 `type` + `server`；IP 匹配规则需走 `evaluate` + `match_response` |
| `endpoints` | 端点模块 **(1.11 新增)** | WireGuard、Tailscale、MASQUE、OpenVPN、OpenConnect 等均作为 Endpoint 配置 |
| `experimental` | 实验性功能 | `cache_file.store_rdrc` 已废弃，统一改为 `store_dns: true` |
| `http_clients` | 共享 HTTP 客户端 **(1.14 新增)** | 替代废弃的 `download_detour`；用于远程 `rule_set`、`providers` 与 `services.dashboard` 下载 |
| `inbounds` | 入站连接 | `tun` 入站的 `stack` 自 1.15 **废弃**、1.17 移除（默认启用自有高性能 `sing-tun` 栈）；`sniff` 与 `domain_strategy` 已移入 `route.rules` |
| `log` | 日志配置 | 生产环境建议 `level: info`、`timestamp: true` |
| `network_namespaces` | 网络命名空间定义 | 供出站 `netns` 等字段按 tag 引用，需要内核与权限支持 |
| `ntp` | 内建 NTP 客户端 | 为 TLS / Shadowsocks / VMess 等协议提供时间，适用于无法自行同步时间的环境 |
| `outbounds` | 出站与策略组 | **已移除** `type: block` 与 `type: dns` 特殊出站（改用路由规则动作 `reject` / `hijack-dns`） |
| `providers` | 外部节点订阅提供者 | 远程订阅使用 `http_client` 指定下载客户端，禁用 `download_detour` |
| `route` | 路由规则与规则集 | 必须显式配置 `default_domain_resolver`（防自举死锁）与 `default_http_client`；`rule_set.tag` 支持数组批量展开 `{tag}` |
| `services` | 面板与附加服务 | 支持 `api`（含内置 Zashboard 下载）、`derp`、`ccm`、`ocm`、`ssm-api`、`usbip` 等 |

## 2. 确定性 AST 迁移规则矩阵（1.8 → 1.15）

| 规则 ID | 废弃版本 | 移除版本 | 废弃写法 / 路径 | 1.15 标准写法（自动转换动作） |
| :--- | :--- | :--- | :--- | :--- |
| `MIG-115-TUN-STACK` | 1.15.0 | 1.17.0 | `inbounds[type=tun].stack` | 移除废弃的 TUN stack 参数（启用 1.15 sing-tun 原生新栈） |
| `MIG-114-DOWNLOAD-DETOUR` | 1.14.0 | 1.16.0 | `route.rule_set[*].download_detour / providers[*].download_detour` | 将 download_detour 迁移为共享 http_clients 与 http_client 引用 |
| `MIG-114-IMPLICIT-HTTP-CLIENT` | 1.14.0 | 1.16.0 | `http_clients / route.default_http_client` | 为远程规则集/Provider 显式补全 http_clients 与 route.default_http_client |
| `MIG-114-TLS-ACME` | 1.14.0 | 1.16.0 | `inbounds[*].tls.acme` | 将内联 tls.acme 迁移为 tls.certificate_provider |
| `MIG-114-DNS-INDEPENDENT-CACHE` | 1.14.0 | 1.16.0 | `dns.independent_cache` | 移除废弃的 dns.independent_cache 选项 |
| `MIG-114-CACHE-STORE-RDRC` | 1.14.0 | 1.16.0 | `experimental.cache_file.store_rdrc` | 将 experimental.cache_file.store_rdrc 替换为 store_dns |
| `MIG-114-DNS-RULE-LEGACY` | 1.14.0 | 1.16.0 | `dns.rules[*].(strategy|rule_set_ip_cidr_accept_empty|ip_cidr|ip_is_private)` | 清理废弃 DNS 规则项并为地址筛选字段补全 match_response |
| `MIG-112-DNS-SERVERS` | 1.12.0 | 1.14.0 | `dns.servers[*].address / dns.fakeip` | 将 1.11 旧版字符串 address DNS 服务器重构为 1.12+ 强类型服务器对象 |
| `MIG-112-OUTBOUND-DNS-RULE` | 1.12.0 | 1.14.0 | `dns.rules[*].outbound / route.default_domain_resolver` | 将废弃的 outbound:any DNS 规则迁移为 route.default_domain_resolver |
| `MIG-112-DIAL-DOMAIN-STRATEGY` | 1.12.0 | 1.14.0 | `outbounds[*].domain_strategy` | 将出站拨号字段 domain_strategy 迁移为 domain_resolver |
| `MIG-111-SPECIAL-OUTBOUNDS` | 1.11.0 | 1.13.0 | `outbounds[type=block|dns] -> route.rules[*].action` | 移除 block/dns 特殊出站并迁移为路由规则动作 (reject / hijack-dns) |
| `MIG-111-INBOUND-SNIFF` | 1.11.0 | 1.13.0 | `inbounds[*].(sniff|sniff_override_destination|sniff_timeout|domain_strategy)` | 将入站上的旧版 sniff 与 domain_strategy 提取为 route.rules 顶部动作 |
| `MIG-110-TUN-ADDRESS` | 1.10.0 | 1.12.0 | `inbounds[type=tun].inet4_address / inet6_address` | 合并 TUN 入站中分离的 IPv4/IPv6 地址与路由段字段 |
| `MIG-108-CLASH-CACHE` | 1.8.0 | 1.10.0 | `experimental.clash_api.cache_file` | 将 experimental.clash_api 下的旧版缓存字段迁移至 experimental.cache_file |

## 3. 核心语法迁移正反例对照（官方 `migration.zh.md` 提炼）

## 4. 工程红线与真实踩坑防呆（Red Lines）

- **[REDLINE-GITHUBUSERCONTENT-DIRECT] 禁止将 githubusercontent.com 放入直连规则集 (direct-domains)**：实测 release-assets.githubusercontent.com 走家宽直连仅 4.5-6.7 KB/s 且伴随 TLS RST/断流，走代理节点可达 7.2 MB/s（差三个数量级）。必须保留在 proxy-domains 中。
- **[REDLINE-AUTO-REDIRECT-MARK-CONFLICT] TUN auto_redirect 与 route.default_mark / outbound.routing_mark 互斥**：启用 tun.auto_redirect 时（如 OpenWrt fw4 nftables），不可同时设置 route.default_mark 或出站 routing_mark，否则会导致内核路由标记冲突。
- **[REDLINE-AUTO-REDIRECT-EXCLUDE-CONFLICT] auto_redirect_disable_mark_mode 与 route_exclude_address_set 互斥**：TUN 入站中 auto_redirect_disable_mark_mode 与 route_exclude_address_set（如 [geoip-cn]）不可同时开启，二者只能选其一。
- **[REDLINE-BOOTSTRAP-RESOLVER] 1.14+ 必须显式指定 route.default_domain_resolver 或 DoH domain_resolver**：1.12 起废弃隐式域名解析，DoH 节点或代理出站若未指定指向直连/hosts 的 domain_resolver，会导致启动时 DNS 自举死锁。

## 5. 实战高频字段设计意图（提炼自 `pk-box` 1.15 注释模板）

| 字段名 | 示例值 | 实战作用与排障解释 |
| :--- | :--- | :--- |
| `tag` | `"hosts_fix"` | 唯一标识，其他规则通过此 tag 引用 |
| `domain_resolver` | `"hosts_fix"` | 先用 hosts_fix 解析服务器域名 |
| `rewrite_ttl` | `300` | 重写 TTL 为 300 秒（5 分钟） |
| `action` | `"evaluate"` | 评估但不立即返回结果[reference:8] |
| `server` | `"cf-dns"` | 使用 Cloudflare DoH |
| `tag` | `"cf"` | 标记为 "cf"（旧版为 "final-cf"） |
| `match_response` | `"cf"` | 匹配之前 evaluate 的 tag |
| `tag` | `"gg"` | 旧版为 "final-gg" |
| `speculative` | `true` | 推测式解析：缓存过期前提前刷新[reference:9] |
| `tag` | `"q9"` | 旧版为 "final-q9" |
| `tag` | `"ag"` | 旧版为 "final-ag" |
| `auto_route` | `true` | 自动添加路由表[reference:12] |
| `strict_route` | `true` | 严格路由，防止流量泄漏[reference:13] |
| `udp_nat_max` | `4096` | UDP NAT 最大会话数 |
| `stack` | `"mixed"` | 混合网络栈[reference:14] |

## 6. 1.15 标准契约生成范式（Best-Practice Skeleton）

```json
{
  "$schema": "https://raw.githubusercontent.com/reF1nd/sing-box/reF1nd-testing-next/docs/schema.json",
  "log": {
    "level": "info",
    "timestamp": true
  },
  "http_clients": [
    {
      "tag": "proxy-hc",
      "detour": "PROXY",
      "version": 2
    }
  ],
  "dns": {
    "servers": [
      {
        "tag": "hosts-bootstrap",
        "type": "hosts",
        "predefined": {
          "cloudflare-dns.com": [
            "1.1.1.1",
            "1.0.0.1"
          ]
        }
      },
      {
        "tag": "proxy-dns",
        "type": "https",
        "server": "cloudflare-dns.com",
        "domain_resolver": "hosts-bootstrap",
        "detour": "PROXY"
      },
      {
        "tag": "direct-dns",
        "type": "udp",
        "server": "223.5.5.5"
      }
    ],
    "rules": [
      {
        "rule_set": [
          "repcz-ads"
        ],
        "action": "reject"
      },
      {
        "rule_set": [
          "geosite-cn"
        ],
        "action": "route",
        "server": "direct-dns"
      }
    ],
    "final": "proxy-dns",
    "optimistic": true
  },
  "inbounds": [
    {
      "type": "tun",
      "tag": "tun-in",
      "address": [
        "172.19.0.1/30",
        "fdfe:dcba:9876::1/126"
      ],
      "auto_route": true,
      "auto_redirect": true,
      "route_exclude_address_set": [
        "geoip-cn"
      ]
    }
  ],
  "outbounds": [
    {
      "type": "selector",
      "tag": "PROXY",
      "outbounds": [
        "DIRECT"
      ],
      "default": "DIRECT"
    },
    {
      "type": "direct",
      "tag": "DIRECT"
    }
  ],
  "route": {
    "default_domain_resolver": "direct-dns",
    "default_http_client": "proxy-hc",
    "rules": [
      {
        "action": "sniff"
      },
      {
        "protocol": "dns",
        "action": "hijack-dns"
      },
      {
        "rule_set": [
          "repcz-ads"
        ],
        "action": "reject"
      },
      {
        "rule_set": [
          "geosite-cn",
          "geoip-cn"
        ],
        "outbound": "DIRECT"
      }
    ],
    "rule_set": [
      {
        "type": "remote",
        "tag": [
          "geosite-cn",
          "geoip-cn"
        ],
        "format": "binary",
        "url": "https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/{tag}.srs",
        "http_client": "proxy-hc",
        "update_interval": "24h"
      }
    ],
    "final": "PROXY"
  },
  "experimental": {
    "cache_file": {
      "enabled": true,
      "path": "/etc/sing-box/cache.db",
      "store_dns": true
    }
  }
}
```


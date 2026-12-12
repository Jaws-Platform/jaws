# Changelog

## [0.102.0](https://github.com/Jaws-Platform/jaws/compare/v0.101.0...v0.102.0) (2026-12-12)


### Features

* **publishing:** add ecr public repositories and publish roles for beacon and worker ([#453](https://github.com/Jaws-Platform/jaws/issues/453)) ([87a8d82](https://github.com/Jaws-Platform/jaws/commit/87a8d822cb624c708c2b236053ece6ca0103628f))


### Reverts

* **publishing:** remove the beacon and worker ecr public repositories and roles ([#455](https://github.com/Jaws-Platform/jaws/issues/455)) ([392ea5d](https://github.com/Jaws-Platform/jaws/commit/392ea5d08ae58e4160b4206674ff1ca9887d2958))

## [0.101.0](https://github.com/Jaws-Platform/jaws/compare/v0.100.0...v0.101.0) (2026-12-06)


### Features

* **foundation:** stage core mirror writer handoffs ([#446](https://github.com/Jaws-Platform/jaws/issues/446)) ([1a0a845](https://github.com/Jaws-Platform/jaws/commit/1a0a845dd80d51d77cdd186a8814635ab7226e05))

## [0.100.0](https://github.com/Jaws-Platform/jaws/compare/v0.99.0...v0.100.0) (2026-12-05)


### Features

* **foundation:** switch private sites to core publishers ([#444](https://github.com/Jaws-Platform/jaws/issues/444)) ([47c0660](https://github.com/Jaws-Platform/jaws/commit/47c06605b685e50d263cfb6198b593e312479c12))

## [0.99.0](https://github.com/Jaws-Platform/jaws/compare/v0.98.0...v0.99.0) (2026-12-04)


### Features

* **foundation:** select a dedicated production writer per site ([#442](https://github.com/Jaws-Platform/jaws/issues/442)) ([841befd](https://github.com/Jaws-Platform/jaws/commit/841befd50843adee654e2ea23ed67cd446551353))

## [0.98.0](https://github.com/Jaws-Platform/jaws/compare/v0.97.0...v0.98.0) (2026-12-03)


### Features

* **workflows:** plan a hub release before its prod approval and apply only that plan ([#423](https://github.com/Jaws-Platform/jaws/issues/423)) ([14a4cb4](https://github.com/Jaws-Platform/jaws/commit/14a4cb44304e477aa9c45dc751103a766e815388))
* **workflows:** preview a hub rollback before its prod approval ([#428](https://github.com/Jaws-Platform/jaws/issues/428)) ([935be83](https://github.com/Jaws-Platform/jaws/commit/935be83b96969b76628c2485327058809b0f95a9))

## [0.97.0](https://github.com/Jaws-Platform/jaws/compare/v0.96.0...v0.97.0) (2026-12-02)


### Features

* **cli:** plan a hub release before its approval, and apply only the approved plan ([#422](https://github.com/Jaws-Platform/jaws/issues/422)) ([94aadc1](https://github.com/Jaws-Platform/jaws/commit/94aadc1c7df2c2b21f3ca90e76d32ad377fd39b7))
* **cli:** word a rollback's plan for what the rolled-back build's next apply would do ([#427](https://github.com/Jaws-Platform/jaws/issues/427)) ([b8dd7fa](https://github.com/Jaws-Platform/jaws/commit/b8dd7fa5ddbef234014677bdd5b8f01e81cb5ad7))
* **foundation:** let the platform's plan roles also trust the hub's main branch ([#424](https://github.com/Jaws-Platform/jaws/issues/424)) ([2d108df](https://github.com/Jaws-Platform/jaws/commit/2d108dfa380082acec987b41fc8a57e958264d4e))
* **monitoring:** add aws-side spending guardrails under monitoring.cost.guardrails ([#426](https://github.com/Jaws-Platform/jaws/issues/426)) ([b68909c](https://github.com/Jaws-Platform/jaws/commit/b68909c7f3a3889e4dae56a589be8b99ad6e3f10))

## [0.96.0](https://github.com/Jaws-Platform/jaws/compare/v0.95.0...v0.96.0) (2026-12-02)


### Features

* **cli:** add private-site deploy ([2c145d0](https://github.com/Jaws-Platform/jaws/commit/2c145d01f9b65ba2a519a83c2cf5a20fb28fa43f))
* **cli:** add the private-site project type and mirror readers to the registry ([49024c7](https://github.com/Jaws-Platform/jaws/commit/49024c77711a8ef4d3a1627d1d0bcac650ff9f32))
* **cli:** read a private site's project file ([fa73a8c](https://github.com/Jaws-Platform/jaws/commit/fa73a8c49ba558d423441a71344fbd7f61367f4a))
* **foundation:** build each private site, its sync role and its mirrors' readers ([e3ee651](https://github.com/Jaws-Platform/jaws/commit/e3ee6516873119364544f1aaa63cf46e06948535))
* **foundation:** build the sign-in pool and the platform roles' private-site grants ([13efdd9](https://github.com/Jaws-Platform/jaws/commit/13efdd997b8d3869435553155bf3b7ce1b4ea695))
* **workflows:** add the private-site deploy workflow ([e065883](https://github.com/Jaws-Platform/jaws/commit/e065883b9b77b70631cf8d44d049a1414a4b775f))


### Bug Fixes

* **cli:** give the real recoveries in the failed-invalidation message ([a60e4e5](https://github.com/Jaws-Platform/jaws/commit/a60e4e5bffcb61a7497543236220275f7a6c66b5))
* **cli:** invalidate private-site paths as cloudfront matches them ([811c03e](https://github.com/Jaws-Platform/jaws/commit/811c03e4d75b0b64d573a022ed6164950d5955d3))
* **cli:** refuse a private site at a public site's preview name, and bound folder length ([d1b7718](https://github.com/Jaws-Platform/jaws/commit/d1b7718edfe0a90a6d3f6c2fc1c3c127845bdaf3))
* **cli:** refuse a private site under a public site's domain ([ac7e6cf](https://github.com/Jaws-Platform/jaws/commit/ac7e6cfed7de29650d00c7647077a40b3609cc7d))


### Documentation

* **repo:** describe private-site invalidation paths and families as built ([604fc59](https://github.com/Jaws-Platform/jaws/commit/604fc5909e19ba8b96d51d1259064c255995f9d4))
* **repo:** document private sites ([26c94e9](https://github.com/Jaws-Platform/jaws/commit/26c94e974ffbb5c9ff22013003d448e3cbb1a6ea))
* **repo:** give the real recovery for a failed private-site invalidation ([64100ae](https://github.com/Jaws-Platform/jaws/commit/64100ae0655030ac7530c223a311b9e6925ba19f))
* **repo:** plan the jaws integration for private sites ([#416](https://github.com/Jaws-Platform/jaws/issues/416)) ([c47ec7c](https://github.com/Jaws-Platform/jaws/commit/c47ec7c4d2d78eb0fd7e80ec6023378d997e461b))

## [0.95.0](https://github.com/Jaws-Platform/jaws/compare/v0.94.0...v0.95.0) (2026-12-02)


### ⚠ BREAKING CHANGES

* **monitoring:** cpu credit alert off by default, monitoring.alerts.cpu_credits: true keeps it ([#412](https://github.com/Jaws-Platform/jaws/issues/412))
* **foundation:** trust only github's immutable oidc subject unless a repo keeps the name form ([#409](https://github.com/Jaws-Platform/jaws/issues/409))

### Features

* **accounts:** manage the accounts' alternate contacts with jaws accounts plan and apply ([#408](https://github.com/Jaws-Platform/jaws/issues/408)) ([830ddfa](https://github.com/Jaws-Platform/jaws/commit/830ddfa721e83c6b51d3f72b6fde979f9a620895))
* **accounts:** manage the accounts' primary contact with jaws accounts plan and apply ([#410](https://github.com/Jaws-Platform/jaws/issues/410)) ([d882503](https://github.com/Jaws-Platform/jaws/commit/d882503e281fda879d3002555a0007ad6f23b842))
* **cli:** add opt-in alternate contacts to the account registry ([#404](https://github.com/Jaws-Platform/jaws/issues/404)) ([f670d5f](https://github.com/Jaws-Platform/jaws/commit/f670d5f10b8ec2bb7814feb8168138759c8cfd94))
* **foundation:** trust only github's immutable oidc subject unless a repo keeps the name form ([#409](https://github.com/Jaws-Platform/jaws/issues/409)) ([bde3793](https://github.com/Jaws-Platform/jaws/commit/bde3793977f04567d68c2bfc93dc13b2b100df8c))
* **monitoring:** add provider budgets, budget alert levels and alert toggles ([#407](https://github.com/Jaws-Platform/jaws/issues/407)) ([c85bd42](https://github.com/Jaws-Platform/jaws/commit/c85bd42b06f6323e37ad4e3352dd4b6a1295c6c4))
* **monitoring:** cpu credit alert off by default, monitoring.alerts.cpu_credits: true keeps it ([#412](https://github.com/Jaws-Platform/jaws/issues/412)) ([355d1f2](https://github.com/Jaws-Platform/jaws/commit/355d1f21eaf8c283a8c8ca6a6979d73f1515982a))


### Documentation

* **repo:** design and plan private sites ([#413](https://github.com/Jaws-Platform/jaws/issues/413)) ([0f5f72b](https://github.com/Jaws-Platform/jaws/commit/0f5f72b853ab13498b253ca91dff3e7a99ca78c5))

## [0.94.0](https://github.com/Jaws-Platform/jaws/compare/v0.93.0...v0.94.0) (2026-12-02)


### Features

* **workflows:** run a hub release's jobs after its apply in prod-rollout ([#402](https://github.com/Jaws-Platform/jaws/issues/402)) ([b8bd290](https://github.com/Jaws-Platform/jaws/commit/b8bd2908462d7befb064c0855a714ec0f7d605d7))

## [0.93.0](https://github.com/Jaws-Platform/jaws/compare/v0.92.0...v0.93.0) (2026-12-02)


### Features

* **foundation:** trust prod-rollout for the infra, monitoring and email apply roles ([#400](https://github.com/Jaws-Platform/jaws/issues/400)) ([f1a438e](https://github.com/Jaws-Platform/jaws/commit/f1a438ef43d3415b271fe49aa9dc4f8e23e0b706))

## [0.92.0](https://github.com/Jaws-Platform/jaws/compare/v0.91.0...v0.92.0) (2026-12-02)


### Features

* **cli:** group the account registry by github organization ([#395](https://github.com/Jaws-Platform/jaws/issues/395)) ([8ad87d1](https://github.com/Jaws-Platform/jaws/commit/8ad87d1d3f9cfca4d8f7a43a12d8bad724496fbf))

## [0.91.0](https://github.com/Jaws-Platform/jaws/compare/v0.90.0...v0.91.0) (2026-12-02)


### Features

* **workflows:** run the site release please job in the caller's release environment ([#390](https://github.com/Jaws-Platform/jaws/issues/390)) ([7bf56b0](https://github.com/Jaws-Platform/jaws/commit/7bf56b075280ff4eaf21f7001d73a286de37a361))

## [0.90.0](https://github.com/Jaws-Platform/jaws/compare/v0.89.0...v0.90.0) (2026-12-01)


### Features

* **workflows:** read the hub's upgrade key from its release environment ([#386](https://github.com/Jaws-Platform/jaws/issues/386)) ([0fe62ff](https://github.com/Jaws-Platform/jaws/commit/0fe62ffacf0f1ac608c42200f005346f53d27504))

## [0.89.0](https://github.com/Jaws-Platform/jaws/compare/v0.88.1...v0.89.0) (2026-12-01)


### Features

* **workflows:** run the hub's release please and upgrade in the release environment ([#384](https://github.com/Jaws-Platform/jaws/issues/384)) ([e4fc9d5](https://github.com/Jaws-Platform/jaws/commit/e4fc9d5dd97efc7855ef263300f76e4062698dd3))

## [0.88.1](https://github.com/Jaws-Platform/jaws/compare/v0.88.0...v0.88.1) (2026-12-01)


### Bug Fixes

* **cli:** read the cost report's dates from the cli's clock, so its test can't age out ([#381](https://github.com/Jaws-Platform/jaws/issues/381)) ([ceb116d](https://github.com/Jaws-Platform/jaws/commit/ceb116d2b76f0dcd555ce4d2a3cf9d7e4c3a94c9))
* **cli:** spell zoho's spf check as zoho takes it, and count already verified as verified ([#380](https://github.com/Jaws-Platform/jaws/issues/380)) ([e8cc598](https://github.com/Jaws-Platform/jaws/commit/e8cc5987abe7c7e252f3b08348c0fcda6edca8ba))


### Documentation

* **repo:** name JWall Engineering LLC as the copyright holder ([#378](https://github.com/Jaws-Platform/jaws/issues/378)) ([4c92e97](https://github.com/Jaws-Platform/jaws/commit/4c92e97e6375de50ab7370230415007c5e6189c8))

## [0.88.0](https://github.com/Jaws-Platform/jaws/compare/v0.87.1...v0.88.0) (2026-11-30)


### Features

* **cli:** add organizational email ([#377](https://github.com/Jaws-Platform/jaws/issues/377)) ([4af602e](https://github.com/Jaws-Platform/jaws/commit/4af602e5f0a99237ab6e017bd217b753900f294e))


### Documentation

* **repo:** design and plan organizational email ([#375](https://github.com/Jaws-Platform/jaws/issues/375)) ([e305b2e](https://github.com/Jaws-Platform/jaws/commit/e305b2e1ea4cf70eb2c480d8b902cf5e429f63d7))

## [0.87.1](https://github.com/Jaws-Platform/jaws/compare/v0.87.0...v0.87.1) (2026-11-30)


### Bug Fixes

* **monitoring:** stop replacing the monitoring node while it is stopped ([#369](https://github.com/Jaws-Platform/jaws/issues/369)) ([7d9b4a4](https://github.com/Jaws-Platform/jaws/commit/7d9b4a4ea2bbbb7207a80bd0471b9d82e7a0c593))


### Documentation

* **repo:** record what the mirror series has shipped ([#367](https://github.com/Jaws-Platform/jaws/issues/367)) ([450a291](https://github.com/Jaws-Platform/jaws/commit/450a29116e9e8cf04fb145ab8d15553e9d09bde8))

## [0.87.0](https://github.com/Jaws-Platform/jaws/compare/v0.86.0...v0.87.0) (2026-11-30)


### Features

* **cli:** add mirror projects ([#365](https://github.com/Jaws-Platform/jaws/issues/365)) ([15c5bb5](https://github.com/Jaws-Platform/jaws/commit/15c5bb5a6d26cc044d9b1fb2dd07fec9496bd95e))

## [0.86.0](https://github.com/Jaws-Platform/jaws/compare/v0.85.1...v0.86.0) (2026-11-30)


### Features

* **identity:** manage identity center access from aws.access ([#364](https://github.com/Jaws-Platform/jaws/issues/364)) ([b83c720](https://github.com/Jaws-Platform/jaws/commit/b83c7208de92d032e92bb01ea42c7b44791baf45))


### Documentation

* **repo:** design and plan mirror projects ([#363](https://github.com/Jaws-Platform/jaws/issues/363)) ([869445c](https://github.com/Jaws-Platform/jaws/commit/869445c1caf44417a3bf34133e3690ad380882cd))
* **repo:** design identity center access from the hub ([#361](https://github.com/Jaws-Platform/jaws/issues/361)) ([9d88da9](https://github.com/Jaws-Platform/jaws/commit/9d88da91a2d6ee37c63b0f09e1bb62260416aa41))

## [0.85.1](https://github.com/Jaws-Platform/jaws/compare/v0.85.0...v0.85.1) (2026-11-30)


### Bug Fixes

* **workflows:** retry the hub's build on ecr public's 429, and correct the docs plan 07 left ([#360](https://github.com/Jaws-Platform/jaws/issues/360)) ([3288c47](https://github.com/Jaws-Platform/jaws/commit/3288c476cd6c1291efec5deea52b14160eb3202f))


### Documentation

* **workflows:** describe the comments app inputs the way a hub passes them ([#358](https://github.com/Jaws-Platform/jaws/issues/358)) ([e24e01b](https://github.com/Jaws-Platform/jaws/commit/e24e01bcadd2860df33b16f81a1ce20f8f5cc00c))

## [0.85.0](https://github.com/Jaws-Platform/jaws/compare/v0.84.1...v0.85.0) (2026-11-30)


### ⚠ BREAKING CHANGES

* **repo:** take the owner's platform out of jaws ([#353](https://github.com/Jaws-Platform/jaws/issues/353))

### Documentation

* **repo:** design projects that stay back on an older hub release ([#338](https://github.com/Jaws-Platform/jaws/issues/338)) ([c6ccae1](https://github.com/Jaws-Platform/jaws/commit/c6ccae1e943e2d83ed748aaf9cf3072b42fb6fa7))


### Code Refactoring

* **repo:** take the owner's platform out of jaws ([#353](https://github.com/Jaws-Platform/jaws/issues/353)) ([b0ce1cc](https://github.com/Jaws-Platform/jaws/commit/b0ce1cce7669f25c65ba4b629c6fcf542286f3f3))

## [0.84.1](https://github.com/Jaws-Platform/jaws/compare/v0.84.0...v0.84.1) (2026-11-29)


### Bug Fixes

* **deps:** take the jaws-ci modules at 0.7.1, whose ecr public login works ([#346](https://github.com/Jaws-Platform/jaws/issues/346)) ([a57cdd0](https://github.com/Jaws-Platform/jaws/commit/a57cdd09777c0f9f81faceec29e89fc62d308f63))

## [0.84.0](https://github.com/Jaws-Platform/jaws/compare/v0.83.0...v0.84.0) (2026-11-28)


### Features

* **config:** trust the hub and create its image repository ([#343](https://github.com/Jaws-Platform/jaws/issues/343)) ([ddf9aa5](https://github.com/Jaws-Platform/jaws/commit/ddf9aa5c559f82dfc2b792b7e116b9eca488f8b8))

## [0.83.0](https://github.com/Jaws-Platform/jaws/compare/v0.82.0...v0.83.0) (2026-11-28)


### Features

* **workflows:** log in to ecr public for the hub's release build, and mask its account ([#342](https://github.com/Jaws-Platform/jaws/issues/342)) ([87052d6](https://github.com/Jaws-Platform/jaws/commit/87052d65898ae6b844c33a0683156b3e2237d1d0))


### Documentation

* **repo:** add plan 06 of the hub split, the hub ([#326](https://github.com/Jaws-Platform/jaws/issues/326)) ([7e0851d](https://github.com/Jaws-Platform/jaws/commit/7e0851d33c6caa61d48dd575656fbc8a5247583e))
* **repo:** add plan 06's final review to the roadmap ([#340](https://github.com/Jaws-Platform/jaws/issues/340)) ([aa8f578](https://github.com/Jaws-Platform/jaws/commit/aa8f578094f04267b043ef9a336ceaccf3ff6457))
* **repo:** add plan 07 of the hub split, the migration ([#333](https://github.com/Jaws-Platform/jaws/issues/333)) ([fe975b5](https://github.com/Jaws-Platform/jaws/commit/fe975b5d0d393d2378689fbe936a82ef08d6697e))
* **repo:** add the hub's trip-ups to the onboarding log ([#341](https://github.com/Jaws-Platform/jaws/issues/341)) ([cfee88f](https://github.com/Jaws-Platform/jaws/commit/cfee88f3692c2d9dad38c44c2fcfe8b563c1955c))
* **repo:** publish the public image under the registry's default alias ([#334](https://github.com/Jaws-Platform/jaws/issues/334)) ([913a361](https://github.com/Jaws-Platform/jaws/commit/913a361221cfbb8641414840985d62157a08848a))
* **repo:** start an onboarding log of every manual step a new platform takes ([#339](https://github.com/Jaws-Platform/jaws/issues/339)) ([b45c19f](https://github.com/Jaws-Platform/jaws/commit/b45c19f0d47f65a60ed741fe972a2d70459dda19))

## [0.82.0](https://github.com/Jaws-Platform/jaws/compare/v0.81.0...v0.82.0) (2026-11-27)


### Features

* **workflows:** run project workflows from a hub's image, and add the hub's workflows ([#323](https://github.com/Jaws-Platform/jaws/issues/323)) ([206f84d](https://github.com/Jaws-Platform/jaws/commit/206f84d97c123169d8567f811ef345fc9cc3eed1))

## [0.81.0](https://github.com/Jaws-Platform/jaws/compare/v0.80.1...v0.81.0) (2026-11-25)


### Features

* **cli:** add white-label hooks with jaws's values as the defaults ([#324](https://github.com/Jaws-Platform/jaws/issues/324)) ([e6f7096](https://github.com/Jaws-Platform/jaws/commit/e6f709659e813147a5670bec11d5977c9baf6778))
* **cli:** ship a generic image with every stack, and publish it to ECR Public ([#317](https://github.com/Jaws-Platform/jaws/issues/317)) ([19b2691](https://github.com/Jaws-Platform/jaws/commit/19b26916fc3e08a7829169e34da45a1745965e37))

## [0.80.1](https://github.com/Jaws-Platform/jaws/compare/v0.80.0...v0.80.1) (2026-11-23)


### Bug Fixes

* **monitoring:** pick up jaws-monitoring 0.9.1's normalizer and schedule fixes ([#321](https://github.com/Jaws-Platform/jaws/issues/321)) ([10e2c57](https://github.com/Jaws-Platform/jaws/commit/10e2c57bb4d2fb092adb4696adf8c20c90e3f333))

## [0.80.0](https://github.com/Jaws-Platform/jaws/compare/v0.79.0...v0.80.0) (2026-11-23)


### Features

* **monitoring:** show an off-hours page at grafana's address ([#319](https://github.com/Jaws-Platform/jaws/issues/319)) ([5586bc2](https://github.com/Jaws-Platform/jaws/commit/5586bc2d8a4f24c9b2736586d9880237bf807c55))

## [0.79.0](https://github.com/Jaws-Platform/jaws/compare/v0.78.1...v0.79.0) (2026-11-23)


### ⚠ BREAKING CHANGES

* **cli:** separate the release's settings from the platform's ([#314](https://github.com/Jaws-Platform/jaws/issues/314))

### Features

* **foundation:** trust the platform's repositories and read the platform from its configuration ([#316](https://github.com/Jaws-Platform/jaws/issues/316)) ([ef89d7a](https://github.com/Jaws-Platform/jaws/commit/ef89d7acf4cc1344e5cde1663edfdb0f8cb42413))


### Code Refactoring

* **cli:** separate the release's settings from the platform's ([#314](https://github.com/Jaws-Platform/jaws/issues/314)) ([27b02c8](https://github.com/Jaws-Platform/jaws/commit/27b02c87d38d35311aaf91ad461e59836722fb3b))

## [0.78.1](https://github.com/Jaws-Platform/jaws/compare/v0.78.0...v0.78.1) (2026-11-23)


### Bug Fixes

* **monitoring:** boot the monitoring node with jaws-monitoring 0.8.2 ([#312](https://github.com/Jaws-Platform/jaws/issues/312)) ([0c6ef44](https://github.com/Jaws-Platform/jaws/commit/0c6ef44e1baa837f4d9edd1d9cdad7081fdaaf3d))

## [0.78.0](https://github.com/Jaws-Platform/jaws/compare/v0.77.1...v0.78.0) (2026-11-22)


### Features

* **monitoring:** add the monitoring and cost stack ([#310](https://github.com/Jaws-Platform/jaws/issues/310)) ([b0f64af](https://github.com/Jaws-Platform/jaws/commit/b0f64af4adae1b82a0e86bfbd840d3d89918667d))

## [0.77.1](https://github.com/Jaws-Platform/jaws/compare/v0.77.0...v0.77.1) (2026-11-22)


### Bug Fixes

* **owner-access:** tag the stack Project=jaws and Repository=Jaws-Platform/jaws ([#303](https://github.com/Jaws-Platform/jaws/issues/303)) ([e944dc0](https://github.com/Jaws-Platform/jaws/commit/e944dc05925b6542108df073e42ec63f8737df35))

## [0.77.0](https://github.com/Jaws-Platform/jaws/compare/v0.76.0...v0.77.0) (2026-11-22)


### ⚠ BREAKING CHANGES

* **tags:** refuse Organization and ManagedBy in project files ([#301](https://github.com/Jaws-Platform/jaws/issues/301))

### Features

* **tags:** refuse Organization and ManagedBy in project files ([#301](https://github.com/Jaws-Platform/jaws/issues/301)) ([0d14672](https://github.com/Jaws-Platform/jaws/commit/0d146721d35badcc8f2138ea1f8f86bd5ebfdb5f))

## [0.76.0](https://github.com/Jaws-Platform/jaws/compare/v0.75.0...v0.76.0) (2026-11-22)


### Features

* **tags:** derive Organization from the project's GitHub owner and stamp ManagedBy JAWS ([#297](https://github.com/Jaws-Platform/jaws/issues/297)) ([f430216](https://github.com/Jaws-Platform/jaws/commit/f430216e2e055c1daf4637563bf8506c6599a503))

## [0.75.0](https://github.com/Jaws-Platform/jaws/compare/v0.74.4...v0.75.0) (2026-11-22)


### Features

* **bot:** harden the records bucket to the bot, its CI roles and the admins ([#296](https://github.com/Jaws-Platform/jaws/issues/296)) ([7400d62](https://github.com/Jaws-Platform/jaws/commit/7400d622787c62d80392175b105e242fbb528d2b))

## [0.74.4](https://github.com/Jaws-Platform/jaws/compare/v0.74.3...v0.74.4) (2026-11-22)


### Bug Fixes

* **bot:** stop the bot instance reading every SSM parameter in the account ([#291](https://github.com/Jaws-Platform/jaws/issues/291)) ([e7c557c](https://github.com/Jaws-Platform/jaws/commit/e7c557cc155d5e218fa1779ff628977eb6508e3f))

## [0.74.3](https://github.com/Jaws-Platform/jaws/compare/v0.74.2...v0.74.3) (2026-11-22)


### Bug Fixes

* **bot:** stop replacing a scheduled bot's instance while it is stopped ([#288](https://github.com/Jaws-Platform/jaws/issues/288)) ([f39445a](https://github.com/Jaws-Platform/jaws/commit/f39445a3434b2c0e17a228ec6b0cf16292e64671))

## [0.74.2](https://github.com/Jaws-Platform/jaws/compare/v0.74.1...v0.74.2) (2026-11-22)


### Bug Fixes

* harden the terraform state bucket policies ([#286](https://github.com/Jaws-Platform/jaws/issues/286)) ([c2d5f44](https://github.com/Jaws-Platform/jaws/commit/c2d5f445218e439616c2a216974b4c41ee779ef9))

## [0.74.1](https://github.com/Jaws-Platform/jaws/compare/v0.74.0...v0.74.1) (2026-11-21)


### Documentation

* open the readme with the shared jaws banner ([#284](https://github.com/Jaws-Platform/jaws/issues/284)) ([368abe7](https://github.com/Jaws-Platform/jaws/commit/368abe70463efc88f5e7e70d5ca8d4cf161a64aa))
* **owner-access:** create the state bucket's policy before the first import ([#282](https://github.com/Jaws-Platform/jaws/issues/282)) ([2e39c7e](https://github.com/Jaws-Platform/jaws/commit/2e39c7e4fa06109bcf0ab0825d1c1799f169dbcb))

## [0.74.0](https://github.com/Jaws-Platform/jaws/compare/v0.73.2...v0.74.0) (2026-11-21)


### Features

* **registry:** register prog-strength-archive, the cold archive of prog strength ([#279](https://github.com/Jaws-Platform/jaws/issues/279)) ([ca0e33e](https://github.com/Jaws-Platform/jaws/commit/ca0e33e83fcfc68fb094bc458aa051acc0aefa5a))

## [0.73.2](https://github.com/Jaws-Platform/jaws/compare/v0.73.1...v0.73.2) (2026-11-21)


### Documentation

* **foundation:** describe the CI role outputs without the deleted repository variables ([#277](https://github.com/Jaws-Platform/jaws/issues/277)) ([5322005](https://github.com/Jaws-Platform/jaws/commit/5322005a2b3e179dad56cf535f3ea64a7bf0bf45))

## [0.73.1](https://github.com/Jaws-Platform/jaws/compare/v0.73.0...v0.73.1) (2026-11-21)


### Bug Fixes

* **foundation:** tag the foundation's resources with the repository that manages them ([#274](https://github.com/Jaws-Platform/jaws/issues/274)) ([83f4960](https://github.com/Jaws-Platform/jaws/commit/83f49600c3298c3818c971403fc1ce6196e28442))

## [0.73.0](https://github.com/Jaws-Platform/jaws/compare/v0.72.0...v0.73.0) (2026-11-21)


### ⚠ BREAKING CHANGES

* build in one account, the production account config.yaml describes ([#271](https://github.com/Jaws-Platform/jaws/issues/271))

### Code Refactoring

* build in one account, the production account config.yaml describes ([#271](https://github.com/Jaws-Platform/jaws/issues/271)) ([34f599a](https://github.com/Jaws-Platform/jaws/commit/34f599a3bc3b8ab4414e6a4f0c46dee90a7dacd1))

## [0.72.0](https://github.com/Jaws-Platform/jaws/compare/v0.71.0...v0.72.0) (2026-11-21)


### Features

* **registry:** register pi-prover, Pi's run records, born in production ([#269](https://github.com/Jaws-Platform/jaws/issues/269)) ([094676d](https://github.com/Jaws-Platform/jaws/commit/094676dea7ab1fa6718019454fae2c18317e8209))

## [0.71.0](https://github.com/Jaws-Platform/jaws/compare/v0.70.0...v0.71.0) (2026-11-21)


### Features

* **registry:** register pi-benchmarks, a dataset born in production ([#267](https://github.com/Jaws-Platform/jaws/issues/267)) ([cfe8933](https://github.com/Jaws-Platform/jaws/commit/cfe89336ce9005aa69a0a83215ed0410fc9a9cac))

## [0.70.0](https://github.com/Jaws-Platform/jaws/compare/v0.69.0...v0.70.0) (2026-11-21)


### Features

* **config:** retire the management account and script its teardown ([#265](https://github.com/Jaws-Platform/jaws/issues/265)) ([0981b83](https://github.com/Jaws-Platform/jaws/commit/0981b8341e6d0235195b2361b8725e4b29a1e198))

## [0.69.0](https://github.com/Jaws-Platform/jaws/compare/v0.68.1...v0.69.0) (2026-11-21)


### Features

* **config:** mark the Braveheart research projects moved to the production account ([#263](https://github.com/Jaws-Platform/jaws/issues/263)) ([00b48d1](https://github.com/Jaws-Platform/jaws/commit/00b48d168697f49fe227bd61337318bd9736183b))

## [0.68.1](https://github.com/Jaws-Platform/jaws/compare/v0.68.0...v0.68.1) (2026-11-21)


### Documentation

* pass the release bot secrets to site-release-please by name ([#261](https://github.com/Jaws-Platform/jaws/issues/261)) ([33d89ae](https://github.com/Jaws-Platform/jaws/commit/33d89aea9b63f7fd3c33b6d327af9de5972c56a2))

## [0.68.0](https://github.com/Jaws-Platform/jaws/compare/v0.67.0...v0.68.0) (2026-11-21)


### Features

* **foundation:** trust Jaws-Platform/jaws as the repository and drop the transfer alias ([#259](https://github.com/Jaws-Platform/jaws/issues/259)) ([3358346](https://github.com/Jaws-Platform/jaws/commit/3358346e20437ff97abb575c33ee3f0f117f6e5d))

## [0.67.0](https://github.com/jwallace145/jaws/compare/v0.66.0...v0.67.0) (2026-11-21)


### Features

* **foundation:** trust Jaws-Platform/jaws ahead of the repository's transfer ([#253](https://github.com/jwallace145/jaws/issues/253)) ([e998453](https://github.com/jwallace145/jaws/commit/e9984536b998d59b1b0e8ef8a90bcc909cd02eb5))

## [0.66.0](https://github.com/jwallace145/jaws/compare/v0.65.0...v0.66.0) (2026-11-19)


### Features

* **foundation:** own the EC2 Spot service-linked role in every account with a task runner ([#250](https://github.com/jwallace145/jaws/issues/250)) ([4a0f2a4](https://github.com/jwallace145/jaws/commit/4a0f2a44697b51ef21333a7c4be13d0d6d6a89bc))

## [0.65.0](https://github.com/jwallace145/jaws/compare/v0.64.0...v0.65.0) (2026-11-19)


### Features

* **config:** start moving braveheart to the production account ([#247](https://github.com/jwallace145/jaws/issues/247)) ([1b31086](https://github.com/jwallace145/jaws/commit/1b31086b311b3ddd505f52e28a2cf79c84b168a3))
* **foundation:** let the infra roles read and create the account's EC2 Spot service-linked role ([#248](https://github.com/jwallace145/jaws/issues/248)) ([68d0a1c](https://github.com/jwallace145/jaws/commit/68d0a1c43eacb9f485db4da9b286d4cdaf5dc6a9))

## [0.64.0](https://github.com/jwallace145/jaws/compare/v0.63.0...v0.64.0) (2026-11-19)


### Features

* **config:** record production's Databricks host and onboard the datasets there ([#243](https://github.com/jwallace145/jaws/issues/243)) ([e886b4e](https://github.com/jwallace145/jaws/commit/e886b4e96e51e10c284f16d7559d752860e259e5))

## [0.63.0](https://github.com/jwallace145/jaws/compare/v0.62.0...v0.63.0) (2026-11-19)


### Features

* **config:** switch Databricks to the production account and retire databricks-poc ([#239](https://github.com/jwallace145/jaws/issues/239)) ([744d815](https://github.com/jwallace145/jaws/commit/744d8154ae92ef0c1f11168ad7474cfb8150d5be))


### Bug Fixes

* **databricks:** name the audit log delivery role per account ([#241](https://github.com/jwallace145/jaws/issues/241)) ([98d7726](https://github.com/jwallace145/jaws/commit/98d772610e88a9d5192e2bf7f026553c1a8785f4))
* **databricks:** never print the client secret outside GitHub Actions ([#233](https://github.com/jwallace145/jaws/issues/233)) ([a3ef15e](https://github.com/jwallace145/jaws/commit/a3ef15e540136018e3ebc6b3209fab331f38ae36))

## [0.62.0](https://github.com/jwallace145/jaws/compare/v0.61.0...v0.62.0) (2026-11-19)


### Features

* **databricks:** a guarded script to tear Databricks down in the management account ([#231](https://github.com/jwallace145/jaws/issues/231)) ([a4d1fdd](https://github.com/jwallace145/jaws/commit/a4d1fdd4c914a23de409944e70e10e90437c4aff))
* **databricks:** follow the one account Databricks is enabled in ([#230](https://github.com/jwallace145/jaws/issues/230)) ([847e2fb](https://github.com/jwallace145/jaws/commit/847e2fb282f869fa4e03e3d101a017bf2a7bdaaf))

## [0.61.0](https://github.com/jwallace145/jaws/compare/v0.60.0...v0.61.0) (2026-11-19)


### Features

* **config:** braveheart-trainer moves to production with its nets ([#228](https://github.com/jwallace145/jaws/issues/228)) ([648050c](https://github.com/jwallace145/jaws/commit/648050c52f256d36a2f594f79884269fcf830ba0))

## [0.60.0](https://github.com/jwallace145/jaws/compare/v0.59.0...v0.60.0) (2026-11-19)


### Features

* **config:** braveheart-selfplay moves to production with its positions ([#226](https://github.com/jwallace145/jaws/issues/226)) ([f4f100e](https://github.com/jwallace145/jaws/commit/f4f100e179a397524bd5de63c1f0d879d216ba6f))

## [0.59.0](https://github.com/jwallace145/jaws/compare/v0.58.0...v0.59.0) (2026-11-18)


### Features

* **config:** record the development account and give the owner access to it ([#223](https://github.com/jwallace145/jaws/issues/223)) ([4f059d2](https://github.com/jwallace145/jaws/commit/4f059d2f5c2f7527482f42bfc3f1915a0d8ae251))
* **datasets:** render a research project's datasets in either account while it moves ([#225](https://github.com/jwallace145/jaws/issues/225)) ([ad46cdf](https://github.com/jwallace145/jaws/commit/ad46cdf339b41281e12911c31afaf1152433c648))

## [0.58.0](https://github.com/jwallace145/jaws/compare/v0.57.0...v0.58.0) (2026-11-18)


### Features

* **config:** the engine gives up its dataset and GPU profiles at the split's cutover ([#221](https://github.com/jwallace145/jaws/issues/221)) ([8d4eae2](https://github.com/jwallace145/jaws/commit/8d4eae24f342011484d32f8b69870aa62846f762))

## [0.57.0](https://github.com/jwallace145/jaws/compare/v0.56.0...v0.57.0) (2026-11-18)


### Features

* **config:** mark cs-survival-guide and main-site moved to the production account ([#219](https://github.com/jwallace145/jaws/issues/219)) ([d32d1f4](https://github.com/jwallace145/jaws/commit/d32d1f433b0821f03b849af46cf5d90a06bf8895))

## [0.56.0](https://github.com/jwallace145/jaws/compare/v0.55.0...v0.56.0) (2026-11-18)


### Features

* **config:** guitar-knowledge-base has moved; start moving cs-survival-guide and main-site ([#217](https://github.com/jwallace145/jaws/issues/217)) ([7ab1c3a](https://github.com/jwallace145/jaws/commit/7ab1c3a26edeb1ee5c0bb640e52dacc986f18bc7))

## [0.55.0](https://github.com/jwallace145/jaws/compare/v0.54.0...v0.55.0) (2026-11-18)


### Features

* **config:** start moving guitar-knowledge-base to the production account ([#215](https://github.com/jwallace145/jaws/issues/215)) ([7eed0d4](https://github.com/jwallace145/jaws/commit/7eed0d460c903f59f9f7c30918950fab1e17fcf1))

## [0.54.0](https://github.com/jwallace145/jaws/compare/v0.53.0...v0.54.0) (2026-11-18)


### Features

* **action:** pull the CLI image from the role's own account ([#211](https://github.com/jwallace145/jaws/issues/211)) ([3bd2b37](https://github.com/jwallace145/jaws/commit/3bd2b37f9b1053a186003a9d781aef177d58c0dc))
* **cli:** destroy the old stack of a site that is moving to production ([#212](https://github.com/jwallace145/jaws/issues/212)) ([604abc1](https://github.com/jwallace145/jaws/commit/604abc152bef1c0fba64cd465d4a1d6434d15665))

## [0.53.0](https://github.com/jwallace145/jaws/compare/v0.52.0...v0.53.0) (2026-11-18)


### Features

* **config:** mark braveheart-bot moved to the production account ([#208](https://github.com/jwallace145/jaws/issues/208)) ([5f8848e](https://github.com/jwallace145/jaws/commit/5f8848e5b8c4ff76f9d970ab75512c0a5f94277e))


### Documentation

* keep the old bot from starting again when a bot moves ([#207](https://github.com/jwallace145/jaws/issues/207)) ([1da640e](https://github.com/jwallace145/jaws/commit/1da640eb2e045a9846021540186e7b5636e1be5f))

## [0.52.0](https://github.com/jwallace145/jaws/compare/v0.51.0...v0.52.0) (2026-11-17)


### Features

* **config:** start moving braveheart-bot to the production account ([#205](https://github.com/jwallace145/jaws/issues/205)) ([0393785](https://github.com/jwallace145/jaws/commit/0393785d720ff41d65546e00ad4309591e1f0e3d))

## [0.51.0](https://github.com/jwallace145/jaws/compare/v0.50.1...v0.51.0) (2026-11-17)


### Features

* **bot:** name secrets relative to the project ([#204](https://github.com/jwallace145/jaws/issues/204)) ([fb63f02](https://github.com/jwallace145/jaws/commit/fb63f0207f8733b774562e6579296a8a6c5eb400))
* **config:** stamp Organization and ManagedBy from the account ([#202](https://github.com/jwallace145/jaws/issues/202)) ([1603dcf](https://github.com/jwallace145/jaws/commit/1603dcf760bf90924699ecc3e3aae773d8fc3b89))

## [0.50.1](https://github.com/jwallace145/jaws/compare/v0.50.0...v0.50.1) (2026-11-17)


### Bug Fixes

* **workflows:** check the tool out at the reusable workflow's own commit ([#200](https://github.com/jwallace145/jaws/issues/200)) ([2a30f3e](https://github.com/jwallace145/jaws/commit/2a30f3e3f151f752c49115f2b7b6e37d711cace5))

## [0.50.0](https://github.com/jwallace145/jaws/compare/v0.49.0...v0.50.0) (2026-11-17)


### Features

* **config:** mark the production account bootstrapped ([#199](https://github.com/jwallace145/jaws/issues/199)) ([47808b3](https://github.com/jwallace145/jaws/commit/47808b3e9680fece8fc85a3af56fcd1b37e772e0))


### Bug Fixes

* **config:** name production's state bucket after its account ([#197](https://github.com/jwallace145/jaws/issues/197)) ([719d94b](https://github.com/jwallace145/jaws/commit/719d94b43138a0925c674a5cbce1da39ef521eaa))

## [0.49.0](https://github.com/jwallace145/jaws/compare/v0.48.0...v0.49.0) (2026-11-17)


### Features

* **config:** record the owner's admin role in the production account ([#195](https://github.com/jwallace145/jaws/issues/195)) ([ced493d](https://github.com/jwallace145/jaws/commit/ced493dcca50b6d9b3045618ebc03345e018852c))
* **foundation:** stop trusting the repository's old name ([#194](https://github.com/jwallace145/jaws/issues/194)) ([260fdb5](https://github.com/jwallace145/jaws/commit/260fdb52c7e8c182b2a47201caf523c3d752c7fe))

## [0.48.0](https://github.com/jwallace145/jaws/compare/v0.47.1...v0.48.0) (2026-11-17)


### Features

* **repo:** the repository is jwallace145/jaws ([#190](https://github.com/jwallace145/jaws/issues/190)) ([877f53d](https://github.com/jwallace145/jaws/commit/877f53d267a5b4eef9463bb71266be84582f4be5))

## [0.47.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.47.0...v0.47.1) (2026-11-17)


### Bug Fixes

* findings from the review of the account move ([#191](https://github.com/jwallace145/jwall-engineering-infra/issues/191)) ([833e4d6](https://github.com/jwallace145/jwall-engineering-infra/commit/833e4d6d17d649ee5a8de46607e49a8f4ebdce36))

## [0.47.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.46.0...v0.47.0) (2026-11-17)


### Features

* **foundation:** one root for the management and the production account ([#185](https://github.com/jwallace145/jwall-engineering-infra/issues/185)) ([7fc4f38](https://github.com/jwallace145/jwall-engineering-infra/commit/7fc4f386c8f071f4c63de7a1b195514a8872c6e3))
* **owner-access:** the owner's admin access in the production account, and the bootstrap runbook ([#186](https://github.com/jwallace145/jwall-engineering-infra/issues/186)) ([eb08d67](https://github.com/jwallace145/jwall-engineering-infra/commit/eb08d67f5c68895106f005ef3754328ff4e12f55))

## [0.46.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.45.0...v0.46.0) (2026-11-17)


### Features

* **foundation:** trust the tool's repository under its new name too ([#184](https://github.com/jwallace145/jwall-engineering-infra/issues/184)) ([a7f6824](https://github.com/jwallace145/jwall-engineering-infra/commit/a7f68247a7179f2c19428268461b91fd7e3de0ff))

## [0.45.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.44.0...v0.45.0) (2026-11-17)


### Features

* **config:** an account view of the configuration, for the move to production ([#182](https://github.com/jwallace145/jwall-engineering-infra/issues/182)) ([9d15464](https://github.com/jwallace145/jwall-engineering-infra/commit/9d154640845b0a364b9dcd9b0e6de43e9f9b6fb6))

## [0.44.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.43.1...v0.44.0) (2026-11-17)


### Features

* **cli:** rename the tool to Jaws, with the old command, file name and variables still accepted ([#180](https://github.com/jwallace145/jwall-engineering-infra/issues/180)) ([0e2246a](https://github.com/jwallace145/jwall-engineering-infra/commit/0e2246a777e3195a39a7a90b5a8e48503d742122))

## [0.43.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.43.0...v0.43.1) (2026-11-17)


### Bug Fixes

* **registry:** read a deployer's IDs from the entry, never from a comment after it ([#178](https://github.com/jwallace145/jwall-engineering-infra/issues/178)) ([b5d98f5](https://github.com/jwallace145/jwall-engineering-infra/commit/b5d98f5afad0a6f5e6c32c2ad91a3250dd44c46b))

## [0.43.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.42.2...v0.43.0) (2026-11-17)


### Features

* **databricks:** a deployer for a workspace project's CI, asked for in its project file ([#176](https://github.com/jwallace145/jwall-engineering-infra/issues/176)) ([2ed9d29](https://github.com/jwallace145/jwall-engineering-infra/commit/2ed9d29744e089928646c593e3ea61a757b79ec8))


### Bug Fixes

* **access:** treat a dataset as ready only once its volume exists ([#175](https://github.com/jwallace145/jwall-engineering-infra/issues/175)) ([bbd0921](https://github.com/jwallace145/jwall-engineering-infra/commit/bbd0921a5428e6ffcba548792eb8a3787efff12c))

## [0.42.2](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.42.1...v0.42.2) (2026-11-16)


### Bug Fixes

* **deps:** pin the module library at 0.25.1 for the dataset reader and catalog fixes ([#173](https://github.com/jwallace145/jwall-engineering-infra/issues/173)) ([4e2d96f](https://github.com/jwallace145/jwall-engineering-infra/commit/4e2d96fcad744e99a1c9af8a40476141731a4240))

## [0.42.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.42.0...v0.42.1) (2026-11-16)


### Bug Fixes

* **foundation:** create producer catalogs after their managed storage ([#171](https://github.com/jwallace145/jwall-engineering-infra/issues/171)) ([4f5060a](https://github.com/jwallace145/jwall-engineering-infra/commit/4f5060a8f980a5852eec34f5a1d1605149bf46ff))

## [0.42.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.41.0...v0.42.0) (2026-11-16)


### Features

* **access:** shared datasets in the consumer's catalog view, one catalog per producer ([#169](https://github.com/jwallace145/jwall-engineering-infra/issues/169)) ([0f0a434](https://github.com/jwallace145/jwall-engineering-infra/commit/0f0a43490bdc231ab2bb9c45a64a14532ea194f0))

## [0.41.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.40.0...v0.41.0) (2026-11-16)


### Features

* **datasets:** onboard braveheart-selfplay's positions ([#165](https://github.com/jwallace145/jwall-engineering-infra/issues/165)) ([eb5eff4](https://github.com/jwallace145/jwall-engineering-infra/commit/eb5eff492ffff9244510589fc0edeb341ffb1acc))

## [0.40.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.39.0...v0.40.0) (2026-11-16)


### Features

* **access:** onboard datasets from datasets/ and reconcile handshakes in a data-access stack ([#164](https://github.com/jwallace145/jwall-engineering-infra/issues/164))d ([48fb27d](https://github.com/jwallace145/jwall-engineering-infra/commit/48fb27d14f0647df4cfeaafb7226343a95d9299b))

## [0.39.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.38.0...v0.39.0) (2026-11-16)


### ⚠ BREAKING CHANGES

* **access:** dataset access by producer and consumer handshake, replacing databricks_share ([#162](https://github.com/jwallace145/jwall-engineering-infra/issues/162))

### Features

* **access:** dataset access by producer and consumer handshake, replacing databricks_share ([#162](https://github.com/jwallace145/jwall-engineering-infra/issues/162)) ([a313991](https://github.com/jwallace145/jwall-engineering-infra/commit/a3139914d1360c18ce4007398ecdcf208c7eeb21))

## [0.38.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.37.0...v0.38.0) (2026-11-16)


### Features

* **config:** share the self-play positions with braveheart-databricks instead of the old bucket ([#160](https://github.com/jwallace145/jwall-engineering-infra/issues/160)) ([90c5389](https://github.com/jwallace145/jwall-engineering-infra/commit/90c5389733d35af452a8f99a428866c731353c95))

## [0.37.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.36.0...v0.37.0) (2026-11-16)


### Features

* **config:** approve the Braveheart split's positions and nets datasets, versioned ([#158](https://github.com/jwallace145/jwall-engineering-infra/issues/158)) ([4d472ce](https://github.com/jwallace145/jwall-engineering-infra/commit/4d472ce0a5875614d356e1decab71603d85bb8e6))

## [0.36.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.35.0...v0.36.0) (2026-11-16)


### Features

* **owner-access:** retire the prog-strength-admin user from the break-glass list ([#156](https://github.com/jwallace145/jwall-engineering-infra/issues/156)) ([9767e81](https://github.com/jwallace145/jwall-engineering-infra/commit/9767e81da50d198663b7bc06ca5baa8e2c8ca273))

## [0.35.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.34.0...v0.35.0) (2026-11-16)


### Features

* **owner-access:** exempt the owner's Identity Center admin role from the hardened bucket policies ([#154](https://github.com/jwallace145/jwall-engineering-infra/issues/154)) ([59b362e](https://github.com/jwallace145/jwall-engineering-infra/commit/59b362e938e56bcaa476a608896027f6d234cf55))

## [0.34.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.33.1...v0.34.0) (2026-11-16)


### Features

* **owner-access:** add the owner's Identity Center admin access as an owner-applied stack ([#152](https://github.com/jwallace145/jwall-engineering-infra/issues/152)) ([9f04b08](https://github.com/jwallace145/jwall-engineering-infra/commit/9f04b08c689152d51ee129032cdd760f7b303e10))

## [0.33.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.33.0...v0.33.1) (2026-11-16)


### Bug Fixes

* **stack:** treat no state file as an empty state, so a new project's first apply works ([#150](https://github.com/jwallace145/jwall-engineering-infra/issues/150)) ([458ecbd](https://github.com/jwallace145/jwall-engineering-infra/commit/458ecbd2e42410a55cd3965e27ae2908a78cdea2))

## [0.33.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.32.0...v0.33.0) (2026-11-16)


### Features

* **bots:** register braveheart-selfplay and braveheart-trainer, and let a project give up a dataset ([#148](https://github.com/jwallace145/jwall-engineering-infra/issues/148)) ([dc6a51b](https://github.com/jwallace145/jwall-engineering-infra/commit/dc6a51b76784d26ca0c2998b405369d468f6011b))

## [0.32.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.31.0...v0.32.0) (2026-11-16)


### Features

* **bots:** run a bot instance on a daily UTC schedule, with bot start and bot stop ([#146](https://github.com/jwallace145/jwall-engineering-infra/issues/146)) ([9601e16](https://github.com/jwallace145/jwall-engineering-infra/commit/9601e16859bf92645bc635dd275b82ef4d2b6829))

## [0.31.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.30.1...v0.31.0) (2026-11-16)


### Features

* **bots:** give braveheart research roles now that its bot is braveheart-bot ([#145](https://github.com/jwallace145/jwall-engineering-infra/issues/145)) ([99a6bd2](https://github.com/jwallace145/jwall-engineering-infra/commit/99a6bd21d48cfa80933a4f968b1fd123e2030b75))
* **bots:** let a bot project drop its bot and become a research project, keeping its records ([#143](https://github.com/jwallace145/jwall-engineering-infra/issues/143)) ([d87652a](https://github.com/jwallace145/jwall-engineering-infra/commit/d87652a0de974c874084e04b0a91a98457bf2754))

## [0.30.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.30.0...v0.30.1) (2026-11-15)


### Bug Fixes

* **bots:** register the Lichess bot as braveheart-bot so its apply policy fits IAM's size limit ([#141](https://github.com/jwallace145/jwall-engineering-infra/issues/141)) ([cf1d0eb](https://github.com/jwallace145/jwall-engineering-infra/commit/cf1d0eb4f147c0043d0a4bce4d41bb14871b7111))

## [0.30.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.29.0...v0.30.0) (2026-11-15)


### Features

* **bots:** let a bot repository pin another repository's engine release ([#139](https://github.com/jwallace145/jwall-engineering-infra/issues/139)) ([bbdedd3](https://github.com/jwallace145/jwall-engineering-infra/commit/bbdedd34c532758360b613e25a32158ec5f01944))
* **bots:** register braveheart-lichess-bot, the engine's Lichess bot in its own repository ([#140](https://github.com/jwallace145/jwall-engineering-infra/issues/140)) ([e525c03](https://github.com/jwallace145/jwall-engineering-infra/commit/e525c03234e4924321baa1e206f642e50db6c16d))
* **databricks:** share the braveheart NNUE dataset with the braveheart-databricks workspace ([#137](https://github.com/jwallace145/jwall-engineering-infra/issues/137)) ([35aabfc](https://github.com/jwallace145/jwall-engineering-infra/commit/35aabfc3e0e2a4703f7cd20a02f5a45def858290))

## [0.29.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.28.1...v0.29.0) (2026-11-15)


### Features

* **bots:** remove the rusty-chess project now that braveheart replaces it ([#135](https://github.com/jwallace145/jwall-engineering-infra/issues/135)) ([11e7315](https://github.com/jwallace145/jwall-engineering-infra/commit/11e731582d24c7af0722ef6e2f9c46c85982f877))

## [0.28.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.28.0...v0.28.1) (2026-11-15)


### Bug Fixes

* **databricks:** give the destroy's wait its own seam so its tests stop catching subprocess sleeps ([#134](https://github.com/jwallace145/jwall-engineering-infra/issues/134)) ([4cea57e](https://github.com/jwallace145/jwall-engineering-infra/commit/4cea57e57cebb7f2abe70ff73bc70856191905d6))
* **databricks:** wait out a deleted workspace that is still attached before destroying its network ([#132](https://github.com/jwallace145/jwall-engineering-infra/issues/132)) ([cfdf673](https://github.com/jwallace145/jwall-engineering-infra/commit/cfdf6730245c15eb8c775a8b413e5e6fb4c2c43f))

## [0.28.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.27.0...v0.28.0) (2026-11-15)


### Features

* **bots:** register the engine as braveheart alongside rusty-chess, under Braveheart-Chess ([#130](https://github.com/jwallace145/jwall-engineering-infra/issues/130)) ([edf470b](https://github.com/jwallace145/jwall-engineering-infra/commit/edf470b3518bcbccdbc669152e5d81bcf0f04c32))

## [0.27.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.26.0...v0.27.0) (2026-11-15)


### Features

* **databricks:** rename the braveheart workspace project to braveheart-databricks ([#127](https://github.com/jwallace145/jwall-engineering-infra/issues/127)) ([4ad9353](https://github.com/jwallace145/jwall-engineering-infra/commit/4ad9353c52ea68c565109f82d34061125bdfbb65))
* **databricks:** share dataset buckets read-only with many workspaces through the host ([#125](https://github.com/jwallace145/jwall-engineering-infra/issues/125)) ([c2aa800](https://github.com/jwallace145/jwall-engineering-infra/commit/c2aa8000f39870a6fc88e6a823749836daef5b69))


### Bug Fixes

* **databricks:** release undeletable settings, grants and bindings from state before destroy ([#128](https://github.com/jwallace145/jwall-engineering-infra/issues/128)) ([e207c43](https://github.com/jwallace145/jwall-engineering-infra/commit/e207c43b335fdd80ad63444cd75a9cc96f138379))

## [0.26.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.25.0...v0.26.0) (2026-11-15)


### Features

* **databricks:** add the serverless shared-objects host workspace to the foundation ([#123](https://github.com/jwallace145/jwall-engineering-infra/issues/123)) ([063fe68](https://github.com/jwallace145/jwall-engineering-infra/commit/063fe680eb6e13525c65c5840b7b056b5d991169))

## [0.25.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.24.0...v0.25.0) (2026-11-15)


### Features

* rebrand JWall Engineering Sites to JWall Engineering Infra in PR comments and docs ([#121](https://github.com/jwallace145/jwall-engineering-infra/issues/121)) ([72085d6](https://github.com/jwallace145/jwall-engineering-infra/commit/72085d6929e09e1599fe1965306151405886fa52))

## [0.24.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.23.3...v0.24.0) (2026-11-15)


### Features

* **databricks:** register the braveheart workspace project ([#120](https://github.com/jwallace145/jwall-engineering-infra/issues/120)) ([b23e1a7](https://github.com/jwallace145/jwall-engineering-infra/commit/b23e1a7ceb22b8827d0f4f3665305b749abcc115))


### Documentation

* **databricks:** run the credentials step with uv and the sample project file ([#118](https://github.com/jwallace145/jwall-engineering-infra/issues/118)) ([637d0ac](https://github.com/jwallace145/jwall-engineering-infra/commit/637d0ac44e5f1bea4e2544120a1cb03168b27ba8))

## [0.23.3](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.23.2...v0.23.3) (2026-11-15)


### Bug Fixes

* **deps:** pin the module library at 0.20.0 for the workspace stack's first-apply fixes ([#116](https://github.com/jwallace145/jwall-engineering-infra/issues/116)) ([46d3434](https://github.com/jwallace145/jwall-engineering-infra/commit/46d3434aa6a25c19a38907609d3e9bebf2526ac2))

## [0.23.2](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.23.1...v0.23.2) (2026-11-15)


### Bug Fixes

* **deps:** pin the module library at 0.19.2 for the audit log listing condition fix ([#114](https://github.com/jwallace145/jwall-engineering-infra/issues/114)) ([f53ba7d](https://github.com/jwallace145/jwall-engineering-infra/commit/f53ba7d3a8de335ccf0b38fd0974f4d043fcf164))

## [0.23.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.23.0...v0.23.1) (2026-11-15)


### Bug Fixes

* **deps:** pin the module library at 0.19.1 for the audit log bucket policy fix ([#112](https://github.com/jwallace145/jwall-engineering-infra/issues/112)) ([29c53fd](https://github.com/jwallace145/jwall-engineering-infra/commit/29c53fd494a1e15253347b665944433b76fc9650))

## [0.23.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.22.0...v0.23.0) (2026-11-15)


### Features

* **databricks:** register the databricks-poc project ([#110](https://github.com/jwallace145/jwall-engineering-infra/issues/110)) ([e6cb811](https://github.com/jwallace145/jwall-engineering-infra/commit/e6cb81178469149820f340b629f4bae75dd749d4))

## [0.22.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.21.1...v0.22.0) (2026-11-14)


### Features

* let a Databricks project list its workspace users in its own file ([#106](https://github.com/jwallace145/jwall-engineering-infra/issues/106)) ([8f06be3](https://github.com/jwallace145/jwall-engineering-infra/commit/8f06be332d894d10adf48b478a35c520c19274aa))

## [0.21.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.21.0...v0.21.1) (2026-11-14)


### Bug Fixes

* share one Databricks readiness deadline and refuse placeholder config before enabling ([#104](https://github.com/jwallace145/jwall-engineering-infra/issues/104)) ([05f080f](https://github.com/jwallace145/jwall-engineering-infra/commit/05f080fec019c5933b4c701cd03d34363227e155))

## [0.21.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.20.0...v0.21.0) (2026-11-14)


### Features

* add Databricks workspace projects with preflight checks, failure diagnosis and an event log ([#102](https://github.com/jwallace145/jwall-engineering-infra/issues/102)) ([05447fd](https://github.com/jwallace145/jwall-engineering-infra/commit/05447fd434eadd9f1cc0764651c36c6354c16ce2))

## [0.20.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.19.0...v0.20.0) (2026-11-14)


### Features

* **bots:** trust rusty-chess's repository under its new name, jwallace145/braveheart ([#100](https://github.com/jwallace145/jwall-engineering-infra/issues/100)) ([cd42a5a](https://github.com/jwallace145/jwall-engineering-infra/commit/cd42a5a65febd58f6a0661e7900ad2de650d7466))

## [0.19.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.18.0...v0.19.0) (2026-11-04)


### Features

* support standalone research projects with central guardrails and a cost ceiling ([#87](https://github.com/jwallace145/jwall-engineering-infra/issues/87)) ([77633f4](https://github.com/jwallace145/jwall-engineering-infra/commit/77633f4d9ecf7ed15c4276ef04faf99af07eef71))

## [0.18.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.17.0...v0.18.0) (2026-11-02)


### Features

* register one task profile per rusty-chess workflow ([#85](https://github.com/jwallace145/jwall-engineering-infra/issues/85)) ([af70052](https://github.com/jwallace145/jwall-engineering-infra/commit/af7005220e6f166caff557b49b3d144cbd63fc78))

## [0.17.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.16.0...v0.17.0) (2026-10-31)


### Features

* add cost report for monthly spend by project and component ([#83](https://github.com/jwallace145/jwall-engineering-infra/issues/83)) ([a5f4ec1](https://github.com/jwallace145/jwall-engineering-infra/commit/a5f4ec13c7d6ecc64d0dabb119be8faa86fbb1ae))

## [0.16.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.15.1...v0.16.0) (2026-10-30)


### Features

* put GPU tasks' scratch on the instance's local NVMe SSD ([#81](https://github.com/jwallace145/jwall-engineering-infra/issues/81)) ([c64b25e](https://github.com/jwallace145/jwall-engineering-infra/commit/c64b25ecb6143ea6223c449201d89ec948412ffb))

## [0.15.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.15.0...v0.15.1) (2026-10-30)


### Bug Fixes

* bump the module library to 0.16.1 so bot applies keep the task role's description ([#79](https://github.com/jwallace145/jwall-engineering-infra/issues/79)) ([6ac7ae2](https://github.com/jwallace145/jwall-engineering-infra/commit/6ac7ae207284eea9556674aed844a2e99a5d8249))

## [0.15.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.14.0...v0.15.0) (2026-10-30)


### Features

* add task profiles and run GPU tasks on dedicated instances ([#78](https://github.com/jwallace145/jwall-engineering-infra/issues/78)) ([f281f69](https://github.com/jwallace145/jwall-engineering-infra/commit/f281f691cbd8d51e1de97b72c8429f41cf74e8fd))
* tag resources ManagedBy=jwall-engineering-infra ([#76](https://github.com/jwallace145/jwall-engineering-infra/issues/76)) ([9b4763e](https://github.com/jwallace145/jwall-engineering-infra/commit/9b4763ee26be37b9f0a80580b9a328a303cda1da))

## [0.14.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.13.0...v0.14.0) (2026-10-30)


### Features

* add the dataset component for kept-forever, append-only project data ([#74](https://github.com/jwallace145/jwall-engineering-infra/issues/74)) ([bce8796](https://github.com/jwallace145/jwall-engineering-infra/commit/bce87968db916f7167e8d647ee89cc214c99d6a5))

## [0.13.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.12.0...v0.13.0) (2026-10-30)


### Features

* run consumer tasks on dedicated, ephemeral EC2 instances ([#72](https://github.com/jwallace145/jwall-engineering-infra/issues/72)) ([3c28a7f](https://github.com/jwallace145/jwall-engineering-infra/commit/3c28a7ffed617c019ee269705245b7becd9bccaf))

## [0.12.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.11.1...v0.12.0) (2026-10-29)


### Features

* **bot:** pin the bot image by name and bump the library to 0.11.0 ([#69](https://github.com/jwallace145/jwall-engineering-infra/issues/69)) ([a21047f](https://github.com/jwallace145/jwall-engineering-infra/commit/a21047fc8786c79e3dc1b68d67e1d22706d42786))


### Bug Fixes

* **bot:** wait for a release's assets before building its image ([#71](https://github.com/jwallace145/jwall-engineering-infra/issues/71)) ([f545357](https://github.com/jwallace145/jwall-engineering-infra/commit/f545357f8428aae9bb5087a31c825da330448d21))

## [0.11.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.11.0...v0.11.1) (2026-10-29)


### Bug Fixes

* **bot:** resolve project paths from the project file, not the working directory ([#64](https://github.com/jwallace145/jwall-engineering-infra/issues/64)) ([cdf1e5d](https://github.com/jwallace145/jwall-engineering-infra/commit/cdf1e5d1ecbd4f38044f806d121504f3f478b368))

## [0.11.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.10.1...v0.11.0) (2026-10-28)


### Features

* add the container-image and lichess-bot kinds ([#60](https://github.com/jwallace145/jwall-engineering-infra/issues/60)) ([7c0271a](https://github.com/jwallace145/jwall-engineering-infra/commit/7c0271a3231f8e3a1f08c6896b58a13bbe4f3a12))
* **bot:** derive bot role ARNs from config.yaml instead of repository variables ([#63](https://github.com/jwallace145/jwall-engineering-infra/issues/63)) ([0a111e4](https://github.com/jwallace145/jwall-engineering-infra/commit/0a111e4be2117b74903076ad9bcdbfebb4e4cabd))

## [0.10.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.10.0...v0.10.1) (2026-10-22)


### Documentation

* say which commit types release and how to ship hidden-type dependency bumps ([#58](https://github.com/jwallace145/jwall-engineering-infra/issues/58)) ([91b598a](https://github.com/jwallace145/jwall-engineering-infra/commit/91b598a87aeadb941f71bbfa8df563d2100c6da0))

## [0.10.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.9.1...v0.10.0) (2026-10-21)


### Features

* **report:** brand the plan and preview comments and post them as the sites app ([#49](https://github.com/jwallace145/jwall-engineering-infra/issues/49)) ([d7b8f13](https://github.com/jwallace145/jwall-engineering-infra/commit/d7b8f133d8c12c9b8021ed3ec524ab27d1a65a0a))

## [0.9.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.9.0...v0.9.1) (2026-10-19)


### Bug Fixes

* **dns:** bump the library to 0.9.1 so the verification TXT value is not double-quoted ([#47](https://github.com/jwallace145/jwall-engineering-infra/issues/47)) ([5030e27](https://github.com/jwallace145/jwall-engineering-infra/commit/5030e273c1042aecc0370b81ee204f3d78c40efe))

## [0.9.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.8.1...v0.9.0) (2026-10-19)


### Features

* **dns:** manage the GitHub Pages domain-verification TXT record and bump the library to 0.9.0 ([#45](https://github.com/jwallace145/jwall-engineering-infra/issues/45)) ([ce8d5eb](https://github.com/jwallace145/jwall-engineering-infra/commit/ce8d5ebf8a92ad3ad8668761efdf226b1371719b))

## [0.8.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.8.0...v0.8.1) (2026-10-17)


### Documentation

* describe the sites CLI, its release pipeline and the version pins ([#43](https://github.com/jwallace145/jwall-engineering-infra/issues/43)) ([4efa8be](https://github.com/jwallace145/jwall-engineering-infra/commit/4efa8be16a3d4211dc451eaf0f4096ee09e0a2f6))

## [0.8.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.7.0...v0.8.0) (2026-10-17)


### Features

* **cli:** serve HTML with must-revalidate and keep cached assets for an hour ([#41](https://github.com/jwallace145/jwall-engineering-infra/issues/41)) ([8f0fab9](https://github.com/jwallace145/jwall-engineering-infra/commit/8f0fab9c0c4d881a49fb41580b22e8290c0f8042))

## [0.7.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.6.1...v0.7.0) (2026-10-17)


### Features

* **actions:** add the composite action and reusable site workflows ([#38](https://github.com/jwallace145/jwall-engineering-infra/issues/38)) ([54a3437](https://github.com/jwallace145/jwall-engineering-infra/commit/54a343763957de1b4885b571b40e7aecfd8cdd94))


### Bug Fixes

* **actions:** use the action from the reusable workflow commit instead of a bumped tag ([#39](https://github.com/jwallace145/jwall-engineering-infra/issues/39)) ([1c46986](https://github.com/jwallace145/jwall-engineering-infra/commit/1c46986869ae2dcad933516c5ff0fd569cf87c7f))

## [0.6.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.6.0...v0.6.1) (2026-10-17)


### Bug Fixes

* **ci:** publish the CLI image from the prod environment and allow re-publishing a tag ([#36](https://github.com/jwallace145/jwall-engineering-infra/issues/36)) ([bfb3a10](https://github.com/jwallace145/jwall-engineering-infra/commit/bfb3a10e6357d914f7a66d6189480734d9ca7674))

## [0.6.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.5.0...v0.6.0) (2026-10-17)


### Features

* **cli:** add the jwall-engineering-sites package, site stack and image ([#30](https://github.com/jwallace145/jwall-engineering-infra/issues/30)) ([a53824f](https://github.com/jwallace145/jwall-engineering-infra/commit/a53824f6fc5f3638bb346971947dabd47f0c777a))


### Bug Fixes

* **cli:** read the package version from __init__.py so release PRs keep uv.lock valid ([#35](https://github.com/jwallace145/jwall-engineering-infra/issues/35)) ([05f9cf8](https://github.com/jwallace145/jwall-engineering-infra/commit/05f9cf857816a27b207234123a0de9bb32114101))

## [0.5.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.4.0...v0.5.0) (2026-10-16)


### Features

* **ecr:** add the jwall-engineering-sites repository and ECR policies ([#27](https://github.com/jwallace145/jwall-engineering-infra/issues/27)) ([de0df48](https://github.com/jwallace145/jwall-engineering-infra/commit/de0df4857e61f99e39059c1b7dfbde45b4066e45))

## [0.4.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.3.0...v0.4.0) (2026-10-16)


### Features

* **s3:** exempt the root user from the hardened bucket policies ([#24](https://github.com/jwallace145/jwall-engineering-infra/issues/24)) ([6b831b2](https://github.com/jwallace145/jwall-engineering-infra/commit/6b831b21b043e39a07e024eb1625609de508a367))

## [0.3.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.2.0...v0.3.0) (2026-10-16)


### Features

* **s3:** harden the state and site bucket policies with library 0.7.0 ([#22](https://github.com/jwallace145/jwall-engineering-infra/issues/22)) ([d7cca1c](https://github.com/jwallace145/jwall-engineering-infra/commit/d7cca1c6d7fb1201900ac8eee49a050cc53b8bf8))

## [0.2.0](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.1.2...v0.2.0) (2026-10-15)


### Features

* **iam:** migrate CI roles to the 0.6.0 per-role modules and managed policy catalog ([#19](https://github.com/jwallace145/jwall-engineering-infra/issues/19)) ([34d856b](https://github.com/jwallace145/jwall-engineering-infra/commit/34d856b6a25a983f9008bcca24919cadb07a7d56))

## [0.1.2](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.1.1...v0.1.2) (2026-10-15)


### Bug Fixes

* **iam:** bump jwall-engineering module to 0.5.0 ([#16](https://github.com/jwallace145/jwall-engineering-infra/issues/16)) ([f0cb9f3](https://github.com/jwallace145/jwall-engineering-infra/commit/f0cb9f3bccbd1829c843febaa3843bf36b48b441))

## [0.1.1](https://github.com/jwallace145/jwall-engineering-infra/compare/v0.1.0...v0.1.1) (2026-10-15)


### Bug Fixes

* **tags:** set the Project tag to jwall-engineering-infra ([#14](https://github.com/jwallace145/jwall-engineering-infra/issues/14)) ([08655c2](https://github.com/jwallace145/jwall-engineering-infra/commit/08655c20481a13cb3004f369fc0884f1ef79f33d))

## 0.1.0 (2026-10-15)


### Features

* **projects:** wire site buckets and CI roles from terraform-library v0.1.0 ([282030c](https://github.com/jwallace145/jwall-engineering-infra/commit/282030ce53dbaaf598e7991652a74a4a0fda48ba))


### Bug Fixes

* **ci-roles:** trust GitHub immutable OIDC subjects for the infra roles ([f3aeb66](https://github.com/jwallace145/jwall-engineering-infra/commit/f3aeb667fbf09b15e4af7abc8f30ad9ac35466f1))
* **projects:** bump jwall-engineering/aws to 0.3.0 for immutable OIDC subjects ([#9](https://github.com/jwallace145/jwall-engineering-infra/issues/9)) ([aab434b](https://github.com/jwallace145/jwall-engineering-infra/commit/aab434bc3789c240e014fd97bcfb423bdfa42605))


### Documentation

* describe consuming the jwall-engineering modules from the terraform registry ([#8](https://github.com/jwallace145/jwall-engineering-infra/issues/8)) ([670d966](https://github.com/jwallace145/jwall-engineering-infra/commit/670d966502e08d9aa4f1b75fe26f39dbe1d2f3ab))

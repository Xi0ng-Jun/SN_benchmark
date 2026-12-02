# Build with both base images preloaded, --pull=false and --network=none.
ARG NODE_IMAGE=node:24.20.0-bookworm-slim
ARG BASE_IMAGE=ssap-alw-agent:2.1.302
FROM ${NODE_IMAGE} AS carrier
WORKDIR /bundle
COPY runtime.tar runtime.sha256 ./
RUN sha256sum -c runtime.sha256 && mkdir /opt/hb-dsh && mkdir /opt/hb-dsh/runtime && tar -xf runtime.tar -C /opt/hb-dsh/runtime
COPY layout.mjs run.mjs prepare.mjs source-lock.json probe.py runtime.sha256 /opt/hb-dsh/
COPY --chmod=0755 dsh-from-snapshot /opt/hb-dsh/bin/dsh-from-snapshot
RUN cp /usr/local/bin/node /opt/hb-dsh/bin/node && /opt/hb-dsh/bin/node -e "if(process.version !== 'v24.20.0') process.exit(1)"
FROM ${BASE_IMAGE}
# Do not change USER, WORKDIR, image ENTRYPOINT or CMD of the site image.
COPY --from=carrier /opt/hb-dsh /opt/hb-dsh
RUN python3 /opt/hb-dsh/probe.py --image-entry

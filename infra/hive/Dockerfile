FROM apache/hive:3.1.3

USER root
# Driver de PostgreSQL para el catalogo
RUN rm -f /opt/hive/lib/postgresql-9.4.1208.jre7.jar
ADD https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar /opt/hive/lib/postgresql.jar
RUN chmod 644 /opt/hive/lib/postgresql.jar

COPY hive-site.xml.tpl /opt/hive/conf/hive-site.xml.tpl